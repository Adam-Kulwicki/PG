"""Cyklicznie aktualizuje Elo i prognozuje przyszłe mecze CS2."""

import argparse
import csv
import logging
import os
import signal
import sqlite3
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from http.client import HTTPException
from math import isfinite
from pathlib import Path
from time import sleep
from typing import Optional

from ..core.elo import EloParameters
from ..core.model import ModelConfiguration, ModelState, lock_model
from ..dataloader import export_history
from ..evaluation.monitor import MONITOR_PATH, archive_cycle, print_report
from ..evaluation.replay import build_model_state, read_events
from ..training.train import load_configuration, save_model_state
from .predict import MatchPrediction, _print_table, predict_matches, publish_predictions
from .update import HISTORY_PATH, MODEL_PATH, refresh_model


LOG = logging.getLogger(__name__)
CYCLE_ERRORS = (OSError, ValueError, csv.Error, HTTPException, OverflowError, sqlite3.Error)
DEFAULT_RESULT_DELAY_HOURS = 3.0
# Najlepsza konfiguracja wyznaczona w optymalizacji (README.md): klasyczne Elo K=16 + score margin 0.5.
DEFAULT_BOOTSTRAP_CONFIGURATION = ModelConfiguration(
    parameters=EloParameters(
        k_factor=16.0,
        initial_rating=1500.0,
        elo_scale=400.0,
        score_margin_weight=0.5,
        form_elo_weight=0.0,
    ),
    half_life_days=None,
    score_margin=True,
    form_window=0,
)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"Zmienna {name} musi mieć wartość logiczną (true/false), otrzymano: {raw!r}")


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError as error:
        raise ValueError(f"Zmienna {name} musi być liczbą, otrzymano: {raw!r}") from error


def bootstrap_model(
    api_url: str,
    model_path: Path,
    history_path: Path,
    *,
    best_params_path: Optional[Path] = None,
    result_delay_hours: float = DEFAULT_RESULT_DELAY_HOURS,
) -> ModelState:
    """Eksportuje historię z PG i buduje początkowy stan Elo pod utrzymaną blokadą."""
    if model_path.resolve() == history_path.resolve():
        raise ValueError("Stan Elo i plik historii CSV wymagają osobnych plików")
    if best_params_path is not None and model_path.resolve() == best_params_path.resolve():
        raise ValueError("Stan Elo i plik parametrów wymagają osobnych plików")

    exported = export_history(api_url, history_path, result_delay_hours)
    cutoff = datetime.now(timezone.utc)
    if best_params_path is not None:
        configuration = load_configuration(best_params_path, as_of=cutoff)
        config_source = str(best_params_path)
    else:
        default_params = model_path.parent / "best_params.json"
        if default_params.exists():
            configuration = load_configuration(default_params, as_of=cutoff)
            config_source = str(default_params)
        else:
            configuration = DEFAULT_BOOTSTRAP_CONFIGURATION
            config_source = "domyślna konfiguracja Elo (K=16, score_margin=0.5)"

    model = build_model_state(read_events(history_path), configuration, cutoff)
    if not model.processed_results:
        raise ValueError("Przed granicą treningu nie było dostępnych wyników")
    save_model_state(model, model_path)
    LOG.info(
        "Zainicjalizowano stan Elo w %s (eksport=%d, przetworzone=%d, drużyny=%d, źródło=%s)",
        model_path, exported, len(model.processed_results), len(model.ratings), config_source,
    )
    return model


def run_cycle(
    api_url: str,
    model_path: Path,
    history_path: Path,
    *,
    monitor_path: Path = MONITOR_PATH,
    publish: bool = False,
    show_table: bool = False,
    bootstrap: bool = False,
    best_params_path: Optional[Path] = None,
    result_delay_hours: float = DEFAULT_RESULT_DELAY_HOURS,
) -> list[MatchPrediction]:
    """Aktualizuje model, a potem tworzy prognozy z tej samej migawki terminarza."""
    if monitor_path.resolve() == model_path.resolve():
        raise ValueError("Archiwum prognoz i stan Elo wymagają osobnych plików")
    if bootstrap:
        model_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_model(model_path):
        if bootstrap and not model_path.exists():
            bootstrap_model(
                api_url,
                model_path,
                history_path,
                best_params_path=best_params_path,
                result_delay_hours=result_delay_hours,
            )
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


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    try:
        default_api_url = (os.getenv("CS2_API_URL") or "").strip() or "http://localhost:3000"
        default_interval = _env_float("CS2_INTERVAL_SECONDS", 300.0)
        default_result_delay = _env_float("CS2_RESULT_DELAY_HOURS", DEFAULT_RESULT_DELAY_HOURS)
        default_bootstrap = _env_bool("CS2_BOOTSTRAP", False)
        default_publish = _env_bool("CS2_PUBLISH", False)
    except ValueError as error:
        parser.error(str(error))

    parser.add_argument("--api-url", default=default_api_url, help="Bazowy adres backendu PG (env: CS2_API_URL)")
    parser.add_argument("--model-state", type=Path, default=MODEL_PATH, help="Plik stanu Elo")
    parser.add_argument("--history", type=Path, default=HISTORY_PATH, help="CSV użyte do treningu lub bootstrapu stanu")
    parser.add_argument("--best-params", type=Path, default=None, help="Opcjonalny plik JSON parametrów używany przez --bootstrap")
    parser.add_argument("--monitor-db", type=Path, default=MONITOR_PATH, help="Archiwum prognoz i wyników SQLite")
    parser.add_argument(
        "--interval-seconds", type=float, default=default_interval,
        help="Odstęp między cyklami w sekundach (env: CS2_INTERVAL_SECONDS)",
    )
    parser.add_argument(
        "--result-delay-hours", type=float, default=default_result_delay,
        help="Szacowane opóźnienie wyniku przy --bootstrap (env: CS2_RESULT_DELAY_HOURS)",
    )
    parser.add_argument("--once", action="store_true", help="Wykonaj jeden cykl i wyświetl tabelę prognoz")
    bootstrap_mode = parser.add_mutually_exclusive_group()
    bootstrap_mode.add_argument(
        "--bootstrap", dest="bootstrap", action="store_true",
        help="Automatycznie pobierz historię i zbuduj stan Elo, gdy brak model_state.json (env: CS2_BOOTSTRAP)",
    )
    bootstrap_mode.add_argument(
        "--no-bootstrap", dest="bootstrap", action="store_false",
        help="Wymagaj istniejącego pliku model_state.json",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="publish", action="store_false", help="Aktualizuj i licz prognozy lokalnie")
    mode.add_argument("--publish", dest="publish", action="store_true", help="Publikuj prognozy w PG (env: CS2_PUBLISH)")
    parser.set_defaults(bootstrap=default_bootstrap, publish=default_publish)

    args = parser.parse_args(argv)
    if not isfinite(args.interval_seconds) or args.interval_seconds <= 0:
        parser.error("Odstęp między cyklami musi być dodatnią, skończoną liczbą sekund")
    if not isfinite(args.result_delay_hours) or args.result_delay_hours <= 0:
        parser.error("Opóźnienie wyniku musi być dodatnią, skończoną liczbą godzin")
    return args


def _handle_sigterm(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    def cycle() -> None:
        run_cycle(
            args.api_url,
            args.model_state,
            args.history,
            monitor_path=args.monitor_db,
            publish=args.publish,
            show_table=args.once,
            bootstrap=args.bootstrap,
            best_params_path=args.best_params,
            result_delay_hours=args.result_delay_hours,
        )

    previous_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        if args.once:
            cycle()
        else:
            run_loop(cycle, args.interval_seconds)
    except CYCLE_ERRORS as error:
        raise SystemExit(str(error)) from error
    except KeyboardInterrupt:
        LOG.info("Agent zakończył pracę")
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)


if __name__ == "__main__":
    main()
