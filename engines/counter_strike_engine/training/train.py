"""Buduje lokalny stan Elo z historii wyników dostępnych przed wskazaną chwilą."""

import argparse
import csv
import json
from dataclasses import asdict, fields
from datetime import datetime, timezone
from itertools import chain
from math import isfinite
from pathlib import Path
from typing import Optional

from ..core.elo import EloParameters
from ..core.model import ModelConfiguration, ModelState, lock_model, write_atomic
from ..evaluation.replay import build_model_state, match_events, read_events


DATA_DIR = Path(__file__).resolve().parents[1] / "data"
STATE_VERSION = 2


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Czas musi być zapisany w formacie ISO 8601")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("Czas musi zawierać strefę czasową")
    return parsed.astimezone(timezone.utc)


def _number(value: float) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError("Wartość liczbowa musi być skończona")
    return value


def _read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        document = json.load(stream)
    if not isinstance(document, dict):
        raise ValueError(f"{path}. Oczekiwano obiektu JSON")
    return document


def _elo_parameters(raw: dict) -> EloParameters:
    return EloParameters(**{field.name: _number(raw[field.name]) for field in fields(EloParameters)})


def load_configuration(path: Path, *, as_of: Optional[datetime] = None) -> ModelConfiguration:
    """Odczytuje parametry w formacie generowanym przez optimize.py."""
    try:
        document = _read_json(path)
        raw = document["parameters"]
        parameters = _elo_parameters(raw)
        half_life = raw["half_life_days"]
        # Optymalizator dobiera parametry na wynikach dostępnych przed granicą testu.
        test_from = document.get("experiment", {}).get("test_from")
        if as_of is not None and test_from is not None and as_of < _timestamp(test_from):
            raise ValueError("Granica treningu poprzedza ustalenie zapisanych parametrów")
        return ModelConfiguration(
            parameters=parameters,
            half_life_days=None if half_life is None else _number(half_life),
            score_margin=parameters.score_margin_weight > 0,
            form_window=raw["form_window"],
        )
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Niepoprawna konfiguracja w {path}. {error}") from error


def save_model_state(model: ModelState, path: Path) -> None:
    """Zapisuje surowe ratingi, historię formy i granicę czasową migawki."""
    if model.as_of is None or model.as_of.utcoffset() is None:
        raise ValueError("Stan modelu wymaga granicy czasowej ze strefą")
    document = {
        "version": STATE_VERSION if model.result_history is not None else 1,
        "as_of": model.as_of.isoformat(),
        "configuration": asdict(model.configuration),
        "ratings": {
            team: {"rating": rating, "updated_at": at.isoformat()}
            for team, (rating, at) in model.ratings.items()
        },
        "recent_form": {
            team: [
                {"starts_at": at.isoformat(), "match_id": match_id, "residual": residual}
                for at, match_id, residual in history
            ]
            for team, history in model.recent_form.items()
        },
        "pending_expectations": {
            match_id: {"starts_at": at.isoformat(), "probability_a": expected}
            for match_id, (at, expected) in model.pending_expectations.items()
        },
        "processed_results": {
            match_id: at.isoformat() for match_id, at in model.processed_results.items()
        },
        "identity_matches": model.identity_matches,
    }
    if model.result_history is not None:
        document["result_history"] = model.result_history
    write_atomic(path, lambda stream: json.dump(
        document, stream, ensure_ascii=False, indent=2, allow_nan=False
    ))


def load_model_state(path: Path) -> ModelState:
    """Odtwarza migawkę i weryfikuje chronologię zapisanych zdarzeń."""
    try:
        document = _read_json(path)
        version = document.get("version")
        if version not in (1, STATE_VERSION):
            raise ValueError("Nieobsługiwana wersja stanu modelu")
        raw = document["configuration"]
        if not isinstance(raw["score_margin"], bool):
            raise ValueError("Ustawienie wpływu wyniku map musi mieć wartość logiczną")
        half_life = raw["half_life_days"]
        model = ModelState(
            configuration=ModelConfiguration(
                parameters=_elo_parameters(raw["parameters"]),
                half_life_days=None if half_life is None else _number(half_life),
                score_margin=raw["score_margin"],
                form_window=raw["form_window"],
            ),
            as_of=_timestamp(document["as_of"]),
            ratings={
                team: (_number(entry["rating"]), _timestamp(entry["updated_at"]))
                for team, entry in document["ratings"].items()
            },
            recent_form={
                team: [
                    (_timestamp(entry["starts_at"]), entry["match_id"], _number(entry["residual"]))
                    for entry in history
                ]
                for team, history in document["recent_form"].items()
            },
            pending_expectations={
                match_id: (_timestamp(entry["starts_at"]), _number(entry["probability_a"]))
                for match_id, entry in document["pending_expectations"].items()
            },
            processed_results={
                match_id: _timestamp(at) for match_id, at in document["processed_results"].items()
            },
            identity_matches=document["identity_matches"],
            result_history=document["result_history"] if version == STATE_VERSION else None,
        )
        if version == STATE_VERSION:
            if not isinstance(model.result_history, dict) or set(model.result_history) != set(model.processed_results):
                raise ValueError("Historia wyników musi odpowiadać przetworzonym meczom")
            for match_id, match in model.result_history.items():
                _, (available_at, _, _) = match_events(match)
                if match_id != match["match_id"] or available_at != model.processed_results[match_id]:
                    raise ValueError(f"Niezgodny zapis wyniku meczu {match_id}")
        state_times = chain(
            model.processed_results.values(),
            (at for _, at in model.ratings.values()),
            (at for at, _ in model.pending_expectations.values()),
            (at for history in model.recent_form.values() for at, _, _ in history),
        )
        if any(at >= model.as_of for at in state_times):
            raise ValueError("Migawka zawiera zdarzenie z granicy czasowej lub późniejsze")
        if not isinstance(model.identity_matches, list):
            raise ValueError("Mecze kontrolne muszą być zapisane jako lista")
        for match in model.identity_matches:
            result_at = model.processed_results.get(match["match_id"], model.as_of)
            teams = (match["team_a_id"], match["team_b_id"])
            if _timestamp(match["starts_at"]) >= result_at or any(
                not isinstance(team, str) or not team for team in teams
            ) or teams[0] == teams[1]:
                raise ValueError("Niepoprawny mecz kontrolny")
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"Niepoprawny stan modelu w {path}. {error}") from error
    return model


def train(
    history: Path,
    best_params: Path = DATA_DIR / "best_params.json",
    output: Path = DATA_DIR / "model_state.json",
    as_of: Optional[datetime] = None,
) -> ModelState:
    """Przelicza historię od zera i zapisuje stan na podaną chwilę."""
    cutoff = datetime.now(timezone.utc) if as_of is None else as_of
    if cutoff.utcoffset() is None:
        raise ValueError("Granica treningu musi zawierać strefę czasową")
    if output.resolve() in (history.resolve(), best_params.resolve()):
        raise ValueError("Stan modelu wymaga osobnego pliku")
    configuration = load_configuration(best_params, as_of=cutoff)
    model = build_model_state(read_events(history), configuration, cutoff.astimezone(timezone.utc))
    if not model.processed_results:
        raise ValueError("Przed granicą treningu nie było dostępnych wyników")
    output.parent.mkdir(parents=True, exist_ok=True)
    with lock_model(output):
        save_model_state(model, output)
    return model


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history_csv", type=Path, help="CSV z historią meczów")
    parser.add_argument("--best-params", type=Path, default=DATA_DIR / "best_params.json")
    parser.add_argument("--output", type=Path, default=DATA_DIR / "model_state.json")
    parser.add_argument("--as-of", help="Granica treningu w ISO 8601, domyślnie bieżący czas UTC")
    args = parser.parse_args()
    try:
        as_of = _timestamp(args.as_of) if args.as_of is not None else None
        model = train(args.history_csv, args.best_params, args.output, as_of)
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))
    print(
        f"Zapisano stan w {args.output} na {model.as_of.isoformat()} "
        f"po przetworzeniu {len(model.processed_results)} wyników "
        f"dla {len(model.ratings)} drużyn."
    )


if __name__ == "__main__":
    main()
