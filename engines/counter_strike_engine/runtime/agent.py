"""Cyklicznie aktualizuje Elo i prognozuje przyszłe mecze CS2."""

import argparse
import csv
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from http.client import HTTPException
from math import isfinite
from pathlib import Path
from time import sleep

from ..core.model import lock_model
from ..evaluation.monitor import MONITOR_PATH, archive_cycle, print_report
from .predict import MatchPrediction, _print_table, predict_matches, publish_predictions
from .update import HISTORY_PATH, MODEL_PATH, refresh_model


LOG = logging.getLogger(__name__)
CYCLE_ERRORS = (OSError, ValueError, csv.Error, HTTPException, OverflowError, sqlite3.Error)


def run_cycle(
    api_url: str,
    model_path: Path,
    history_path: Path,
    *,
    monitor_path: Path = MONITOR_PATH,
    publish: bool = False,
    show_table: bool = False,
) -> list[MatchPrediction]:
    """Aktualizuje model, a potem tworzy prognozy z tej samej migawki terminarza."""
    if monitor_path.resolve() == model_path.resolve():
        raise ValueError("Archiwum prognoz i stan Elo wymagają osobnych plików")
    with lock_model(model_path):
        model, matches, summary = refresh_model(model_path, history_path, api_url)
        generated_at = datetime.now(timezone.utc)
        predictions = predict_matches(model, matches, generated_at)
        # Zapis lokalny poprzedza POST, więc awaria podczas publikacji
        # nie usuwa dowodu tego, co model przewidział przed meczem.
        archive_cycle(monitor_path, api_url, model, predictions)
        LOG.info(
            "Nowe wyniki %d | korekty %d | wycofania %d | odtworzenie historii %s | prognozy %d",
            summary.added, summary.corrected, summary.withdrawn,
            "tak" if summary.replayed else "nie", len(predictions),
        )
        if show_table:
            _print_table(predictions, model.ratings)
        print_report(monitor_path, api_url)
        if publish:
            sent, skipped = publish_predictions(api_url, predictions)
            LOG.info("Potwierdzone prognozy w PG %d | pominięte po starcie %d", sent, skipped)
    return predictions


def run_loop(cycle: Callable[[], None], interval_seconds: float) -> None:
    """Ponawia cykl po krótkiej przerwie, wydłużanej przy kolejnych awariach."""
    retry_limit = min(interval_seconds, 300.0)
    first_delay = min(5.0, retry_limit)
    delay = first_delay
    while True:
        try:
            cycle()
        except CYCLE_ERRORS as error:
            LOG.warning("Nie udało się wykonać cyklu. Ponowienie za %g s. %s", delay, error)
            sleep(delay)
            delay = min(delay * 2, retry_limit)
        else:
            delay = first_delay
            sleep(interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://localhost:3000", help="Bazowy adres backendu PG")
    parser.add_argument("--model-state", type=Path, default=MODEL_PATH, help="Plik stanu Elo")
    parser.add_argument("--history", type=Path, default=HISTORY_PATH, help="CSV użyte do treningu stanu w wersji 1")
    parser.add_argument("--monitor-db", type=Path, default=MONITOR_PATH, help="Archiwum prognoz i wyników SQLite")
    parser.add_argument("--interval-seconds", type=float, default=300.0, help="Odstęp między cyklami")
    parser.add_argument("--once", action="store_true", help="Wykonaj jeden cykl i wyświetl tabelę prognoz")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="publish", action="store_false", help="Aktualizuj i licz prognozy lokalnie")
    mode.add_argument("--publish", dest="publish", action="store_true", help="Publikuj prognozy w PG")
    parser.set_defaults(publish=False)
    args = parser.parse_args()
    if not isfinite(args.interval_seconds) or args.interval_seconds <= 0:
        parser.error("Odstęp między cyklami musi być dodatnią, skończoną liczbą sekund")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    def cycle() -> None:
        run_cycle(
            args.api_url, args.model_state, args.history,
            monitor_path=args.monitor_db, publish=args.publish, show_table=args.once,
        )

    try:
        if args.once:
            cycle()
        else:
            run_loop(cycle, args.interval_seconds)
    except CYCLE_ERRORS as error:
        parser.exit(1, f"{error}\n")
    except KeyboardInterrupt:
        LOG.info("Agent zakończył pracę")


if __name__ == "__main__":
    main()
