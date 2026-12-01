"""Synchronizuje zapisany stan Elo z wynikami meczów CS2 w PG."""

import argparse
import csv
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path

from ..dataloader import CSV_COLUMNS, _history_row, _timestamp, fetch_matches
from ..core.model import ModelState, lock_model
from .predict import verify_match_identity
from ..evaluation.replay import MatchEvent, apply_events, build_model_state, match_events, read_events, sort_events
from ..training.train import DATA_DIR, load_model_state, save_model_state


MODEL_PATH = DATA_DIR / "model_state.json"
HISTORY_PATH = DATA_DIR / "history_pg.csv"
RESULT_FIELDS = ("team_a_id", "team_b_id", "winner_team_id", "maps_won_a", "maps_won_b")
MATCH_STATUSES = {"CANCELLED", "FINISHED", "LIVE", "POSTPONED", "SCHEDULED"}


@dataclass(frozen=True)
class UpdateSummary:
    added: int
    corrected: int
    withdrawn: int
    replayed: bool


def _must_replay(model: ModelState, events: list[MatchEvent]) -> bool:
    last_result = max(((at, match_id) for match_id, at in model.processed_results.items()), default=None)
    for at, is_result, match in events:
        if is_result and last_result is not None and (at, match["match_id"]) <= last_result:
            return True
        if not is_result and model.configuration.form_window:
            # Forma potrzebuje oczekiwania z chwili startu. Po późniejszej aktualizacji
            # ratingu danej drużyny da się je odzyskać tylko przez odtworzenie zdarzeń.
            for team_id in (match["team_a_id"], match["team_b_id"]):
                if team_id in model.ratings and model.ratings[team_id][1] >= at:
                    return True
    return False


def reconcile_results(
    model: ModelState, matches: list[dict], observed_at: datetime
) -> tuple[ModelState, UpdateSummary]:
    """Nakłada kompletną migawkę odpowiedzi PG na lokalną historię wyników."""
    if model.result_history is None or model.as_of is None:
        raise ValueError("Stan modelu wymaga historii przetworzonych wyników")
    if observed_at.utcoffset() is None or observed_at < model.as_of:
        raise ValueError("Czas odczytu wyników musi mieć strefę i nie może poprzedzać stanu modelu")
    observed_at = observed_at.astimezone(timezone.utc)
    history = model.result_history.copy()
    additions = []
    corrected = withdrawn = 0

    for match in matches:
        if match.get("sport") != "CS2":
            continue
        match_id = str(match["id"])
        previous = history.get(match_id)
        if match.get("status") != "FINISHED" or match.get("winner") not in ("HOME", "AWAY"):
            # Brak meczu na liście może wynikać z paginacji. Wycofujemy wynik tylko
            # po odczytaniu rekordu znanego meczu z nierozstrzygniętym statusem.
            if previous and match.get("status") in MATCH_STATUSES and {
                str(match.get("home_participant_id")), str(match.get("away_participant_id"))
            } == {previous["team_a_id"], previous["team_b_id"]}:
                del history[match_id]
                withdrawn += 1
            continue

        if _timestamp(match.get("match_date")) >= observed_at:
            continue
        values = _history_row(match, None, observed_at=observed_at)
        current = dict(zip(CSV_COLUMNS, map(str, values)))
        available_at = _timestamp(current["result_available_at"])
        if available_at > observed_at:
            continue
        reported_at = current["result_available_at"] if current["result_time_source"] == "reported" else None
        if reported_at is not None:
            current["reported_result_at"] = reported_at

        if previous is None:
            additions.append(current)
        else:
            same_start = _timestamp(previous["starts_at"]) == _timestamp(current["starts_at"])
            same_result = same_start and all(previous.get(field, "") == current[field] for field in RESULT_FIELDS)
            previous_reported = previous.get("reported_result_at")
            if previous.get("result_time_source") == "reported":
                previous_reported = previous["result_available_at"]
            if same_result and (reported_at is None or (
                previous_reported is not None and _timestamp(previous_reported) == available_at
            )):
                continue
            if not same_result:
                # Skorygowana treść staje się znana w chwili odczytu. Replay usuwa
                # poprzednią aktualizację Elo i stosuje poprawiony wynik bez cofania jego dostępności.
                current["result_available_at"] = observed_at.isoformat()
                current["result_time_source"] = "observed"
            corrected += 1
        history[match_id] = current

    if not additions and not corrected and not withdrawn:
        return model, UpdateSummary(0, 0, 0, False)

    events = sort_events([event for match in additions for event in match_events(match)])
    replayed = bool(corrected or withdrawn or _must_replay(model, events))
    # Granica modelu jest wyłączna, więc obejmuje też wyniki znane w chwili odczytu.
    cutoff = observed_at + timedelta(microseconds=1)
    if replayed:
        events = sort_events([event for match in history.values() for event in match_events(match)])
        updated = build_model_state(events, model.configuration, cutoff)
        if not updated.identity_matches:
            updated.identity_matches = model.identity_matches
    else:
        updated = deepcopy(model)
        # Sprawdzenie kolejności pozwala odtworzyć start sprzed migawki, gdy rating
        # drużyny z tej chwili można obliczyć z ostatniej zapisanej aktualizacji.
        updated.as_of = None
        apply_events(events, updated)
        updated.as_of = cutoff
        updated.result_history = history
    return updated, UpdateSummary(len(additions), corrected, withdrawn, replayed)


def refresh_model(
    model_path: Path, history_path: Path, api_url: str,
) -> tuple[ModelState, list[dict], UpdateSummary]:
    """Pobiera dane i zapisuje pełny stan. Wywołujący utrzymuje blokadę modelu."""
    model = load_model_state(model_path)
    verify_match_identity(model, api_url)
    legacy = model.result_history is None
    if legacy:
        # Zgodność całej migawki potwierdza, że podano dokładnie historię jej treningu.
        restored = build_model_state(read_events(history_path), model.configuration, model.as_of)
        if replace(restored, result_history=None) != model:
            raise ValueError(f"CSV {history_path} jest niezgodny ze stanem modelu. Podaj historię użytą w train")
        model = restored

    # Odczyt wszystkich statusów obejmuje też jawnie wycofane wyniki i terminarz.
    # API filtruje po starcie, więc ograniczenie datą zgubiłoby starsze korekty.
    matches = list(fetch_matches(api_url, status=None))
    updated, summary = reconcile_results(model, matches, datetime.now(timezone.utc))
    if legacy or updated is not model:
        save_model_state(updated, model_path)
    return updated, matches, summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://localhost:3000", help="Bazowy adres backendu PG")
    parser.add_argument("--model-state", type=Path, default=MODEL_PATH, help="Plik stanu Elo")
    parser.add_argument("--history", type=Path, default=HISTORY_PATH, help="CSV użyte do treningu stanu w wersji 1")
    args = parser.parse_args()
    try:
        with lock_model(args.model_state):
            _, _, summary = refresh_model(args.model_state, args.history, args.api_url)
    except (OSError, ValueError, csv.Error, HTTPException, OverflowError) as error:
        parser.exit(1, f"{error}\n")
    print(
        f"Nowe wyniki {summary.added} | korekty {summary.corrected} | wycofania {summary.withdrawn}"
        f" | odtworzenie historii {'tak' if summary.replayed else 'nie'}"
    )


if __name__ == "__main__":
    main()
