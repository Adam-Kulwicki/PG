#!/usr/bin/env python3
"""Cykliczny agent piłkarski V7: auto-bootstrap, okresowy retrain i publikacja prognoz do PG."""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
from time import sleep


LOG = logging.getLogger(__name__)
ENGINE_DIR = Path(__file__).resolve().parent
CYCLE_ERRORS = (OSError, ValueError, RuntimeError, subprocess.CalledProcessError)
REQUIRED_MODEL_FILES = (
    "catboost.cbm",
    "poisson_models.joblib",
    "metadata.json",
    "finished_snapshot.json",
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
    raise ValueError(
        f"Zmienna {name} musi mieć wartość logiczną (true/false), otrzymano: {raw!r}"
    )


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError as error:
        raise ValueError(
            f"Zmienna {name} musi być liczbą, otrzymano: {raw!r}"
        ) from error


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as error:
        raise ValueError(
            f"Zmienna {name} musi być liczbą całkowitą, otrzymano: {raw!r}"
        ) from error


def _model_ready(model_dir: Path) -> bool:
    return all((model_dir / filename).is_file() for filename in REQUIRED_MODEL_FILES)


def _model_stale(model_dir: Path, retrain_days: float) -> bool:
    if retrain_days <= 0:
        return False
    meta_path = model_dir / "metadata.json"
    if not meta_path.is_file():
        return True
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        cutoff_raw = str(meta["cutoff_utc"])
        cutoff = datetime.fromisoformat(cutoff_raw.replace("Z", "+00:00"))
        if cutoff.tzinfo is None:
            return True
        age_seconds = (datetime.now(timezone.utc) - cutoff.astimezone(timezone.utc)).total_seconds()
        return age_seconds >= retrain_days * 86400.0
    except (OSError, KeyError, TypeError, ValueError):
        return True


def _replace_model_dir(staging_dir: Path, target_dir: Path) -> None:
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    backup_dir = target_dir.with_name(f"{target_dir.name}.old")
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    if target_dir.exists():
        target_dir.rename(backup_dir)
    try:
        staging_dir.rename(target_dir)
    except OSError:
        if backup_dir.exists() and not target_dir.exists():
            backup_dir.rename(target_dir)
        raise
    else:
        if backup_dir.exists():
            shutil.rmtree(backup_dir)


def train_bundle(
    api_url: str,
    model_dir: Path,
    *,
    download_limit: int = 1000,
    pause: float = 0.0,
) -> None:
    """Pobiera zakończone mecze piłkarskie z PG i atomowo buduje pakiet modeli V7."""
    LOG.info("Budowanie pakietu V7 w %s na podstawie danych z %s...", model_dir, api_url)
    model_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = model_dir.with_name(f"{model_dir.name}.staging")
    if staging_dir.exists():
        shutil.rmtree(staging_dir)

    with tempfile.TemporaryDirectory(prefix="football_train_") as tmp_dir:
        finished_path = Path(tmp_dir) / "finished.json"
        try:
            subprocess.run(
                [
                    sys.executable,
                    str(ENGINE_DIR / "download.py"),
                    "--base-url",
                    api_url.rstrip("/"),
                    "--sport",
                    "FOOTBALL",
                    "--status",
                    "FINISHED",
                    "--limit",
                    str(download_limit),
                    "--pause",
                    str(pause),
                    "--output",
                    str(finished_path),
                ],
                cwd=str(ENGINE_DIR),
                check=True,
            )
            subprocess.run(
                [
                    sys.executable,
                    str(ENGINE_DIR / "train_production_v7.py"),
                    "--finished-json",
                    str(finished_path),
                    "--output-dir",
                    str(staging_dir),
                ],
                cwd=str(ENGINE_DIR),
                check=True,
            )
            if not _model_ready(staging_dir):
                raise RuntimeError(f"Trening nie wygenerował kompletnego pakietu w {staging_dir}")
            _replace_model_dir(staging_dir, model_dir)
            LOG.info("Zapisano kompletny pakiet modeli V7 w %s", model_dir)
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir)


def run_cycle(
    api_url: str,
    data_dir: Path,
    *,
    publish: bool = False,
    bootstrap: bool = False,
    retrain_days: float = 7.0,
    forecast_days: int = 7,
    max_matches: int = 200,
    model_name: str = "Football_Hybrid_V7",
    pause: float = 0.0,
) -> None:
    """Wykonuje jeden cykl (opcjonalny bootstrap/retrain + prognozowanie i wysyłka V7)."""
    clean_api_url = api_url.rstrip("/")
    model_dir = data_dir / "models_v7"
    state_file = data_dir / "published_state.json"

    needs_initial = not _model_ready(model_dir)
    needs_retrain = (not needs_initial) and bootstrap and _model_stale(model_dir, retrain_days)

    if needs_initial:
        if not bootstrap:
            raise FileNotFoundError(
                f"Brak kompletnego pakietu V7 w {model_dir}. Użyj --bootstrap lub uruchom train_production_v7.py"
            )
        train_bundle(clean_api_url, model_dir, pause=pause)
    elif needs_retrain:
        LOG.info(
            "Pakiet modeli V7 w %s jest starszy niż %g dni — uruchamianie odświeżenia...",
            model_dir,
            retrain_days,
        )
        train_bundle(clean_api_url, model_dir, pause=pause)

    data_dir.mkdir(parents=True, exist_ok=True)
    child_env = os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="football_runs_") as runs_dir:
        command = [
            sys.executable,
            str(ENGINE_DIR / "runner.py"),
            "--api-base",
            clean_api_url,
            "--model-dir",
            str(model_dir),
            "--days",
            str(forecast_days),
            "--max-matches",
            str(max_matches),
            "--pause",
            str(pause),
            "--model-name",
            model_name,
            "--runs-dir",
            runs_dir,
            "--state-file",
            str(state_file),
        ]
        if publish:
            child_env["PREDICTIONS_API_URL"] = f"{clean_api_url}/api/v1/predictions"
            command.append("--publish")
            if clean_api_url.startswith("http://"):
                command.append("--allow-http-post")

        subprocess.run(command, cwd=str(ENGINE_DIR), env=child_env, check=True)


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


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    try:
        default_api_url = (
            (os.getenv("FOOTBALL_API_URL") or os.getenv("BACKEND_URL") or "").strip()
            or "http://localhost:3000"
        )
        default_data_dir = Path(
            (os.getenv("FOOTBALL_DATA_DIR") or "").strip() or str(ENGINE_DIR)
        )
        default_interval = _env_float("FOOTBALL_INTERVAL_SECONDS", 3600.0)
        default_retrain_days = _env_float("FOOTBALL_RETRAIN_DAYS", 7.0)
        default_forecast_days = _env_int("FOOTBALL_FORECAST_DAYS", 7)
        default_max_matches = _env_int("FOOTBALL_MAX_MATCHES", 200)
        default_pause = _env_float("FOOTBALL_PAUSE_SECONDS", 0.0)
        default_model_name = (os.getenv("FOOTBALL_MODEL_NAME") or "").strip() or "Football_Hybrid_V7"
        default_bootstrap = _env_bool("FOOTBALL_BOOTSTRAP", False)
        default_publish = _env_bool("FOOTBALL_PUBLISH", False)
    except ValueError as error:
        parser.error(str(error))

    parser.add_argument(
        "--api-url",
        default=default_api_url,
        help="Bazowy adres backendu PG (env: FOOTBALL_API_URL / BACKEND_URL)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=default_data_dir,
        help="Katalog na pakiet models_v7/ oraz published_state.json (env: FOOTBALL_DATA_DIR)",
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=default_interval,
        help="Odstęp między cyklami w sekundach (env: FOOTBALL_INTERVAL_SECONDS)",
    )
    parser.add_argument(
        "--retrain-days",
        type=float,
        default=default_retrain_days,
        help="Co ile dni odświeżać pakiet modeli przy --bootstrap; 0 wyłącza (env: FOOTBALL_RETRAIN_DAYS)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=default_forecast_days,
        help="Horyzont prognozowanych meczów SCHEDULED w dniach (env: FOOTBALL_FORECAST_DAYS)",
    )
    parser.add_argument(
        "--max-matches",
        type=int,
        default=default_max_matches,
        help="Maksymalna liczba zaplanowanych meczów w cyklu (env: FOOTBALL_MAX_MATCHES)",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=default_pause,
        help="Przerwa w sekundach między stronami GET (env: FOOTBALL_PAUSE_SECONDS)",
    )
    parser.add_argument(
        "--model-name",
        default=default_model_name,
        help="Nazwa modelu zapisywana w POST /api/v1/predictions (env: FOOTBALL_MODEL_NAME)",
    )
    parser.add_argument("--once", action="store_true", help="Wykonaj jeden cykl i zakończ")

    bootstrap_mode = parser.add_mutually_exclusive_group()
    bootstrap_mode.add_argument(
        "--bootstrap",
        dest="bootstrap",
        action="store_true",
        help="Automatycznie wytrenuj i okresowo odświeżaj pakiet V7 z backendu (env: FOOTBALL_BOOTSTRAP)",
    )
    bootstrap_mode.add_argument(
        "--no-bootstrap",
        dest="bootstrap",
        action="store_false",
        help="Wymagaj istniejącego pakietu models_v7/ w --data-dir",
    )

    publish_mode = parser.add_mutually_exclusive_group()
    publish_mode.add_argument(
        "--dry-run",
        dest="publish",
        action="store_false",
        help="Policz prognozy lokalnie bez wysyłania POST",
    )
    publish_mode.add_argument(
        "--publish",
        dest="publish",
        action="store_true",
        help="Publikuj prognozy do POST /api/v1/predictions (env: FOOTBALL_PUBLISH)",
    )
    parser.set_defaults(bootstrap=default_bootstrap, publish=default_publish)

    args = parser.parse_args(argv)
    if not isfinite(args.interval_seconds) or args.interval_seconds <= 0:
        parser.error("Odstęp między cyklami musi być dodatnią, skończoną liczbą sekund")
    if not isfinite(args.retrain_days) or args.retrain_days < 0:
        parser.error("--retrain-days musi być nieujemną, skończoną liczbą dni")
    if args.days < 1 or args.max_matches < 1 or not isfinite(args.pause) or args.pause < 0:
        parser.error("--days i --max-matches muszą być dodatnie, a --pause nieujemne")
    return args


def _handle_sigterm(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    def cycle() -> None:
        run_cycle(
            args.api_url,
            args.data_dir,
            publish=args.publish,
            bootstrap=args.bootstrap,
            retrain_days=args.retrain_days,
            forecast_days=args.days,
            max_matches=args.max_matches,
            model_name=args.model_name,
            pause=args.pause,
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
        LOG.info("Agent piłkarski V7 zakończył pracę")
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)


if __name__ == "__main__":
    main()
