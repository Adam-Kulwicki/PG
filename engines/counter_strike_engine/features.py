"""Buduje przedmeczowe cechy drużyn z chronologicznej historii CS2."""

import argparse
import csv
import json
from bisect import insort
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import takewhile
from math import isfinite
from pathlib import Path
from typing import Optional, TextIO

from .core.elo import EloParameters
from .core.model import ModelConfiguration, ModelState, write_atomic
from .evaluation.replay import MatchEvent, Prediction, _map_score, apply_events, read_events
from .training.train import DATA_DIR, _read_json, _timestamp, load_configuration


FORM_WINDOWS = (5, 10, 20)
ACTIVITY_WINDOWS = (7, 30, 90)
H2H_LAST = 3
ELO_FEATURES = ("a_elo_rating", "b_elo_rating", "elo_rating_diff", "elo_probability_a")
TEAM_FEATURES = (
    "matches", "wins", "losses", "streak", "residual_mean_last_20",
    *(f"win_rate_last_{size}" for size in FORM_WINDOWS),
    "map_results", "map_win_rate", "map_win_rate_last_20", "mean_map_margin", "clean_sweep_rate",
    "days_since_match", *(f"matches_last_{days}d" for days in ACTIVITY_WINDOWS),
)
SIDE_PROBABILITIES = (
    "elo_probability_a", "h2h_win_rate_a", *(f"h2h_last_{index}_a" for index in range(1, H2H_LAST + 1)),
)
FEATURE_NAMES = (
    *ELO_FEATURES, *(f"{side}_{name}" for side in "ab" for name in TEAM_FEATURES),
    "h2h_matches", *SIDE_PROBABILITIES[1:],
)
ROW_COLUMNS = ("match_id", "starts_at", "result_available_at", "team_a_id", "team_b_id", "a_won")
FEATURE_VERSION = 1
FeatureValues = dict[str, Optional[float]]


@dataclass(order=True, frozen=True)
class TeamResult:
    starts_at: datetime
    match_id: str
    opponent: str = field(compare=False)
    won: bool = field(compare=False)
    residual: float = field(compare=False)
    map_score: Optional[tuple[int, int]] = field(compare=False)


@dataclass(frozen=True)
class FeatureRow:
    match_id: str
    starts_at: datetime
    result_available_at: datetime
    team_a_id: str
    team_b_id: str
    a_won: bool
    values: FeatureValues


@dataclass(frozen=True)
class FeatureDataset:
    rows: list[FeatureRow]
    configuration: ModelConfiguration
    first_eligible_at: Optional[datetime]
    history_matches: int


def _fraction(numerator: float, denominator: int) -> Optional[float]:
    return numerator / denominator if denominator else None


def _map_results(history: list[TeamResult]) -> list[tuple[int, int]]:
    return [result.map_score for result in history if result.map_score is not None]


def _map_win_rate(scores: list[tuple[int, int]]) -> Optional[float]:
    return _fraction(sum(won for won, _ in scores), sum(won + lost for won, lost in scores))


def _team_values(history: list[TeamResult], at: datetime) -> FeatureValues:
    recent = history[-20:]
    last = history[-1] if history else None
    wins = sum(result.won for result in history)
    streak = 0
    if last is not None:
        consecutive = sum(1 for _ in takewhile(lambda result: result.won == last.won, reversed(history)))
        streak = consecutive if last.won else -consecutive
    scores = _map_results(history)
    values: FeatureValues = {
        "matches": len(history), "wins": wins, "losses": len(history) - wins, "streak": streak,
        "residual_mean_last_20": _fraction(sum(result.residual for result in recent), len(recent)),
        "map_results": len(scores), "map_win_rate": _map_win_rate(scores),
        "map_win_rate_last_20": _map_win_rate(_map_results(recent)),
        "mean_map_margin": _fraction(sum(won - lost for won, lost in scores), len(scores)),
        "clean_sweep_rate": _fraction(sum(lost == 0 for _, lost in scores), len(scores)),
        "days_since_match": (at - last.starts_at) / timedelta(days=1) if last else None,
    }
    for size in FORM_WINDOWS:
        window = recent[-size:]
        values[f"win_rate_last_{size}"] = _fraction(sum(result.won for result in window), len(window))
    for days in ACTIVITY_WINDOWS:
        lower_bound = at - timedelta(days=days)
        values[f"matches_last_{days}d"] = sum(result.starts_at >= lower_bound for result in history)
    return values


class FeatureHistory:
    """Przechowuje stan Elo i wyniki dostępne do chwili prognozy."""

    def __init__(self, configuration: ModelConfiguration) -> None:
        self.elo = ModelState(configuration)
        self.teams: dict[str, list[TeamResult]] = {}

    def values(
        self, team_a: str, team_b: str, at: datetime, probability_a: Optional[float] = None
    ) -> FeatureValues:
        rating_a, rating_b = self.elo.rating_at(team_a, at), self.elo.rating_at(team_b, at)
        history_a, history_b = self.teams.get(team_a, []), self.teams.get(team_b, [])
        meetings = [result.won for result in history_a if result.opponent == team_b]
        values: FeatureValues = {
            "a_elo_rating": rating_a, "b_elo_rating": rating_b, "elo_rating_diff": rating_a - rating_b,
            "elo_probability_a": self.elo.probability(team_a, team_b, at) if probability_a is None else probability_a,
            "h2h_matches": len(meetings), "h2h_win_rate_a": _fraction(sum(meetings), len(meetings)),
        }
        for side, history in (("a", history_a), ("b", history_b)):
            values.update({f"{side}_{name}": value for name, value in _team_values(history, at).items()})
        for index in range(1, H2H_LAST + 1):
            values[f"h2h_last_{index}_a"] = float(meetings[-index]) if index <= len(meetings) else None
        return values

    def record(self, prediction: Prediction, map_score: Optional[tuple[int, int]]) -> None:
        team_a, team_b = prediction.team_a_id, prediction.team_b_id
        a_won = prediction.winner_team_id == team_a
        residual = float(a_won) - prediction.probability_a
        if map_score == (0, 0):
            map_score = None
        if map_score is not None and min(map_score) < 0:
            raise ValueError("Liczba wygranych map nie może być ujemna")
        reverse_score = (map_score[1], map_score[0]) if map_score is not None else None
        for team, opponent, won, error, score in (
            (team_a, team_b, a_won, residual, map_score),
            (team_b, team_a, not a_won, -residual, reverse_score),
        ):
            # Wynik może przyjść z opóźnieniem. Okna formy są uporządkowane według chwili gry.
            insort(self.teams.setdefault(team, []), TeamResult(
                prediction.predicted_at, prediction.match_id, opponent, won, error, score,
            ))


def replay_features(
    events: list[MatchEvent],
    configuration: ModelConfiguration,
    *,
    on_prediction: Optional[Callable[[FeatureHistory, Prediction], None]] = None,
    as_of: Optional[datetime] = None,
) -> FeatureHistory:
    """Używa tego samego zegara i kolejności wyników co dotychczasowe Elo."""
    if as_of is not None and as_of.utcoffset() is None:
        raise ValueError("Czas stanu cech musi zawierać strefę czasową")
    history = FeatureHistory(configuration)
    pending: dict[str, Prediction] = {}

    def at_start(prediction: Prediction) -> None:
        pending[prediction.match_id] = prediction
        if on_prediction is not None:
            on_prediction(history, prediction)

    def at_result(match: dict[str, str]) -> None:
        # Odchylenie porównujemy z prognozą sprzed meczu, również gdy wynik przyszedł dużo później.
        history.record(pending.pop(match["match_id"]), _map_score(match))

    known_events = events if as_of is None else list(takewhile(lambda event: event[0] < as_of, events))
    apply_events(known_events, history.elo, at_start, on_result=at_result)
    history.elo.as_of = as_of
    return history


def build_feature_dataset(
    events: list[MatchEvent], configuration: ModelConfiguration, first_eligible_at: Optional[datetime] = None
) -> FeatureDataset:
    if first_eligible_at is not None and first_eligible_at.utcoffset() is None:
        raise ValueError("Początek zbioru cech musi zawierać strefę czasową")
    rows: list[FeatureRow] = []
    result_times = {match["match_id"]: at for at, is_result, match in events if is_result}

    def collect(history: FeatureHistory, prediction: Prediction) -> None:
        at = prediction.predicted_at
        if first_eligible_at is not None and at < first_eligible_at:
            return
        team_a, team_b = prediction.team_a_id, prediction.team_b_id
        values = history.values(team_a, team_b, at, prediction.probability_a)
        # Wynik przewidywanego meczu trafia wyłącznie do osobnej kolumny etykiety.
        rows.append(FeatureRow(
            prediction.match_id, at, result_times[prediction.match_id], team_a, team_b,
            team_a == prediction.winner_team_id, values,
        ))

    replay_features(events, configuration, on_prediction=collect)
    if not rows:
        raise ValueError("Brak meczów po ustaleniu parametrów Elo")
    return FeatureDataset(rows, configuration, first_eligible_at, len(result_times))


def swapped_values(values: FeatureValues) -> FeatureValues:
    """Zamienia wszystkie cechy zależne od kolejności drużyn."""
    swapped = {}
    for name, value in values.items():
        if name.startswith("a_"):
            swapped["b_" + name[2:]] = value
        elif name.startswith("b_"):
            swapped["a_" + name[2:]] = value
        elif name == "elo_rating_diff":
            swapped[name] = -value if value is not None else None
        elif name in SIDE_PROBABILITIES:
            swapped[name] = 1 - value if value is not None else None
        else:
            swapped[name] = value
    return swapped


def write_features(path: Path, dataset: FeatureDataset) -> None:
    def write_csv(stream: TextIO) -> None:
        writer = csv.writer(stream)
        writer.writerow((*ROW_COLUMNS, *FEATURE_NAMES))
        for row in dataset.rows:
            writer.writerow((
                row.match_id, row.starts_at.isoformat(), row.result_available_at.isoformat(),
                row.team_a_id, row.team_b_id, int(row.a_won), *(row.values[name] for name in FEATURE_NAMES),
            ))

    write_atomic(path, write_csv)
    metadata = {
        "version": FEATURE_VERSION, "configuration": asdict(dataset.configuration),
        "first_eligible_at": dataset.first_eligible_at.isoformat() if dataset.first_eligible_at else None,
        "history_matches": dataset.history_matches, "sha256": sha256(path.read_bytes()).hexdigest(),
    }
    write_atomic(path.with_suffix(".meta.json"), lambda stream: json.dump(metadata, stream, indent=2))


def configuration_from_metadata(raw: dict) -> ModelConfiguration:
    settings = dict(raw)
    parameters = EloParameters(**settings.pop("parameters"))
    return ModelConfiguration(parameters=parameters, **settings)


def read_features(path: Path) -> FeatureDataset:
    """Wczytuje cechy i przypisaną im konfigurację Elo."""
    metadata = _read_json(path.with_suffix(".meta.json"))
    if metadata["version"] != FEATURE_VERSION or metadata["sha256"] != sha256(path.read_bytes()).hexdigest():
        raise ValueError("CSV z cechami wymaga zgodnych metadanych. Wygeneruj go ponownie")
    configuration = configuration_from_metadata(metadata["configuration"])
    rows = []
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if tuple(reader.fieldnames or ()) != (*ROW_COLUMNS, *FEATURE_NAMES):
            raise ValueError("Niepoprawne kolumny CSV z cechami")
        for row in reader:
            values = {name: float(row[name]) if row[name] else None for name in FEATURE_NAMES}
            starts_at = _timestamp(row["starts_at"])
            result_at = _timestamp(row["result_available_at"])
            if row["a_won"] not in ("0", "1") or result_at <= starts_at:
                raise ValueError(f"Niepoprawna etykieta lub czas wyniku meczu {row['match_id']}")
            if any(value is not None and not isfinite(value) for value in values.values()):
                raise ValueError(f"Nieskończona cecha meczu {row['match_id']}")
            if any(values[name] is None for name in ELO_FEATURES):
                raise ValueError(f"Brak wymaganych cech Elo dla meczu {row['match_id']}")
            rows.append(FeatureRow(
                row["match_id"], starts_at, result_at, row["team_a_id"], row["team_b_id"],
                row["a_won"] == "1", values,
            ))
    eligible_at = metadata["first_eligible_at"]
    return FeatureDataset(rows, configuration, _timestamp(eligible_at) if eligible_at else None, metadata["history_matches"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history_csv", type=Path)
    parser.add_argument("--best-params", type=Path, default=DATA_DIR / "best_params.json")
    parser.add_argument("--output", type=Path, default=DATA_DIR / "features.csv")
    args = parser.parse_args()
    try:
        protected = {args.history_csv.resolve(), args.best_params.resolve()}
        destinations = {args.output.resolve(), args.output.with_suffix(".meta.json").resolve()}
        if args.output.suffix != ".csv" or protected & destinations:
            raise ValueError("Podaj osobny plik wynikowy z rozszerzeniem .csv")
        configuration = load_configuration(args.best_params)
        # Dopiero po zakończeniu wcześniejszej walidacji znamy zoptymalizowane parametry Elo.
        test_from = _read_json(args.best_params).get("experiment", {}).get("test_from")
        dataset = build_feature_dataset(read_events(args.history_csv), configuration, _timestamp(test_from) if test_from else None)
        write_features(args.output, dataset)
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))
    print(f"Zapisano {len(dataset.rows)} meczów i {len(FEATURE_NAMES)} cech w {args.output}")


if __name__ == "__main__":
    main()
