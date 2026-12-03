"""Odtwarza lokalną historię meczów i pokazuje prognozy Elo. Wstepnie na podstawie loklanego pliku CSV"""
"""Planowane jest rozszerzenie o pobieranie historii meczów z API HLTV, ale obecnie nie jest to zaimplementowane."""

import argparse
import csv
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from itertools import takewhile
from pathlib import Path
from typing import Optional

from ..core.elo import EloParameters
from ..core.model import ModelConfiguration, ModelState


MATCH_COLUMNS = {
    "match_id", "starts_at", "result_available_at",
    "team_a_id", "team_b_id", "winner_team_id",
}
MAP_SCORE_COLUMNS = ("maps_won_a", "maps_won_b")
MatchEvent = tuple[datetime, bool, dict[str, str]]


@dataclass(frozen=True)
class Prediction:
    """Prognoza z odtworzenia meczu wraz z wynikiem potrzebnym do jej oceny."""

    match_id: str
    predicted_at: datetime
    team_a_id: str
    team_b_id: str
    winner_team_id: str
    probability_a: float


def read_events(path: Path) -> list[MatchEvent]:
    """Wczytuje osobne zdarzenia rozpoczęcia meczu i dostępności wyniku."""
    events = [] 
    seen_match_ids = set() 
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True) 
        missing = MATCH_COLUMNS.difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Brak kolumn w {path} ({', '.join(sorted(missing))})")

        for row in reader:
            try:
                match = {column: (row[column] or "").strip() for column in MATCH_COLUMNS}
                if not all(match.values()):
                    raise ValueError("Brakuje wartości w jednej z wymaganych kolumn")
                if match["match_id"] in seen_match_ids:
                    raise ValueError(f"Powtórzony identyfikator meczu {match['match_id']}")
                start, result = match_events(match)
            except ValueError as error:
                raise ValueError(f"{path}, wiersz {reader.line_num}. {error}") from error

            seen_match_ids.add(match["match_id"])
            for column in MAP_SCORE_COLUMNS:
                match[column] = (row.get(column) or "").strip()
            if row.get("result_time_source"):
                match["result_time_source"] = row["result_time_source"]
            events.extend((start, result))

    return sort_events(events)


def match_events(match: dict[str, str]) -> tuple[MatchEvent, MatchEvent]:
    """Waliduje chronologię wyniku i tworzy zdarzenia w formacie replay."""
    teams = {match["team_a_id"], match["team_b_id"]}
    if len(teams) != 2 or match["winner_team_id"] not in teams:
        raise ValueError("Mecz wymaga dwóch drużyn i zwycięzcy z tej pary")
    starts_at = datetime.fromisoformat(match["starts_at"].replace("Z", "+00:00"))
    result_at = datetime.fromisoformat(match["result_available_at"].replace("Z", "+00:00"))
    if starts_at.utcoffset() is None or result_at.utcoffset() is None:
        raise ValueError("Czasy muszą zawierać strefę czasową")
    if result_at <= starts_at:
        raise ValueError("Wynik musi być dostępny po starcie meczu")
    return (starts_at, False, match), (result_at, True, match)


def sort_events(events: list[MatchEvent]) -> list[MatchEvent]:
    # Przy tym samym czasie start (False) jest przed wynikiem (True).
    # Prognoza korzysta więc tylko z wyników znanych przed rozpoczęciem meczu.
    return sorted(events, key=lambda event: (event[0], event[1], event[2]["match_id"]))


def _map_score(match: dict[str, str]) -> Optional[tuple[int, int]]:
    """Zwraca wynik map, jeśli historia zawiera tę parę wartości."""
    maps_a, maps_b = (match.get(column, "") for column in MAP_SCORE_COLUMNS)
    if not maps_a or not maps_b:
        return None
    try:
        return int(maps_a), int(maps_b)
    except ValueError as error:
        raise ValueError("Wynik map wymaga dwóch liczb całkowitych") from error


def apply_events(
    events: list[MatchEvent],
    model: ModelState,
    publish: Optional[Callable[[Prediction], None]] = None,
    prediction_from: Optional[datetime] = None,
    *,
    on_result: Optional[Callable[[dict[str, str]], None]] = None,
) -> None:
    """Przetwarza wyniki i opcjonalnie przekazuje prognozy z chwili startu."""
    for at, result_available, match in events:
        match_id = match["match_id"]
        team_a, team_b = match["team_a_id"], match["team_b_id"]
        winner = match["winner_team_id"]

        if result_available:
            try:
                map_score = _map_score(match) if model.configuration.score_margin else None
                model.record_result(match_id, team_a, team_b, winner == team_a, at, map_score)
                if on_result is not None:
                    on_result(match)
            except ValueError as error:
                raise ValueError(f"Mecz {match_id}. {error}") from error
            continue

        should_publish = publish is not None and (prediction_from is None or at >= prediction_from)
        if should_publish or model.configuration.form_window:
            probability = model.probability(
                team_a, team_b, at, match_id=match_id, apply_form=should_publish
            )
            if should_publish:
                publish(Prediction(match_id, at, team_a, team_b, winner, probability))


def build_model_state(
    events: list[MatchEvent], configuration: ModelConfiguration, as_of: datetime
) -> ModelState:
    """Buduje stan z wyników dostępnych ściśle przed granicą treningu."""
    if as_of.utcoffset() is None:
        raise ValueError("Granica treningu musi zawierać strefę czasową")

    model = ModelState(configuration)
    past_events = list(takewhile(lambda event: event[0] < as_of, events))
    apply_events(past_events, model)
    model.as_of = as_of
    model.result_history = {
        match["match_id"]: match for _, is_result, match in past_events if is_result
    }

    # Kilka ostatnich wyników pomaga wykryć zmianę identyfikatorów bazy PG.
    anchor_ids = set(list(model.processed_results)[-3:])
    model.identity_matches = [
        {
            "match_id": match["match_id"],
            "starts_at": at.isoformat(),
            "team_a_id": match["team_a_id"],
            "team_b_id": match["team_b_id"],
        }
        for at, result_available, match in past_events
        if not result_available and match["match_id"] in anchor_ids
    ]
    return model


def replay_events(
    events: list[MatchEvent],
    half_life_days: Optional[float] = None,
    *,
    score_margin: bool = False,
    form_window: int = 0,
    parameters: EloParameters = EloParameters(),
    prediction_from: Optional[datetime] = None,
    on_prediction: Optional[Callable[[Prediction], None]] = None,
) -> tuple[list[Prediction], dict[str, float]]:
    """Odtwarza zdarzenia i zwraca prognozy oraz ranking końcowy."""
    if prediction_from is not None and prediction_from.tzinfo is None:
        raise ValueError("Początek prognoz musi zawierać strefę czasową")

    model = ModelState(ModelConfiguration(parameters, half_life_days, score_margin, form_window))
    predictions: list[Prediction] = []
    publish = predictions.append if on_prediction is None else on_prediction
    apply_events(events, model, publish, prediction_from)

    if not events:
        return predictions, {}
    # Porównujemy drużyny na tę samą chwilę, zachowując surowe ratingi w stanie.
    last_event_at = events[-1][0]
    return predictions, {team: model.rating_at(team, last_event_at) for team in model.ratings}


def replay(
    path: Path,
    half_life_days: Optional[float] = None,
    *,
    score_margin: bool = False,
    form_window: int = 0,
    parameters: EloParameters = EloParameters(),
) -> None:
    """Pokazuje prognozy przedmeczowe, rzeczywiste wyniki i końcowe ratingi."""
    predictions, final_ratings = replay_events(
        read_events(path), half_life_days,
        score_margin=score_margin, form_window=form_window, parameters=parameters,
    )
    for prediction in predictions:
        probability_a = prediction.probability_a
        print(
            f"{prediction.match_id} | {prediction.team_a_id} {probability_a:.1%} | "
            f"{prediction.team_b_id} {1 - probability_a:.1%} | wygrana {prediction.winner_team_id}"
        )

    print("\nKońcowe ratingi Elo")
    for team, rating in sorted(final_ratings.items(), key=lambda entry: (-entry[1], entry[0])):
        print(f"{team}  {rating:.1f}")


def add_feature_arguments(parser: argparse.ArgumentParser) -> None:
    """Dodaje opcje wyniku map i formy do poleceń silnika."""
    parser.add_argument("--score-margin", action="store_true", help="Uwzględnij przewagę map w Elo")
    parser.add_argument(
        "--form-window", type=int, default=0, help="Liczba ostatnich meczów w formie (0 wyłącza)"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Odtwórz prognozy Elo z historii meczów")
    parser.add_argument("history_csv", type=Path, help="Ścieżka do lokalnego CSV z meczami")
    parser.add_argument(
        "--half-life-days",
        type=float,
        help="Liczba dni, po których odchylenie Elo od 1500 maleje o połowę",
    )
    add_feature_arguments(parser)
    args = parser.parse_args()
    try:
        replay(
            args.history_csv,
            args.half_life_days,
            score_margin=args.score_margin,
            form_window=args.form_window,
        )
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))


#przykladowe dzialanie na ewentach z pliku lokalnego CSV:
#fake-001 | onyx-falcons 50.0% | copper-wolves 50.0% | wygrana onyx-falcons
#fake-002 | ivory-comets 50.0% | violet-foxes 50.0% | wygrana ivory-comets
#fake-003 | violet-foxes 45.4% | onyx-falcons 54.6% | wygrana onyx-falcons
#fake-004 | copper-wolves 45.4% | ivory-comets 54.6% | wygrana copper-wolves
#fake-005 | onyx-falcons 54.6% | ivory-comets 45.4% | wygrana onyx-falcons
#fake-006 | copper-wolves 54.6% | violet-foxes 45.4% | wygrana violet-foxes
#fake-007 | onyx-falcons 58.3% | violet-foxes 41.7% | wygrana violet-foxes
#fake-008 | ivory-comets 50.0% | copper-wolves 50.0% | wygrana ivory-comets
#fake-009 | copper-wolves 45.4% | silver-lynx 54.6% | wygrana copper-wolves
#fake-010 | copper-wolves 44.1% | onyx-falcons 55.9% | wygrana onyx-falcons
#fake-011 | silver-lynx 46.7% | violet-foxes 53.3% | wygrana silver-lynx
#fake-012 | onyx-falcons 55.9% | silver-lynx 44.1% | wygrana onyx-falcons

#Końcowe ratingi Elo
#onyx-falcons  1554.7
#ivory-comets  1500.0
#violet-foxes  1488.5
#silver-lynx  1485.5
#copper-wolves  1471.3
