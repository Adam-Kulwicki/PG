"""Cykliczny agent NBA: auto-bootstrap modelu XGBoost + Monte Carlo i publikacja predykcji do PG."""

import argparse
import logging
import os
import signal
from collections.abc import Callable, Sequence
from math import isfinite
from pathlib import Path
from time import sleep

import requests

from monte_carlo import run_monte_carlo
from prepare_data import (
    build_matchup_features,
    fetch_nba_info_from_server,
    load_server_data,
    prepare_training_data,
    resolve_team_abbr,
)
from send import send_prediction_to_backend
from train import load_model, train_model


LOG = logging.getLogger(__name__)
CYCLE_ERRORS = (OSError, ValueError, RuntimeError, requests.RequestException)
DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "models"
REQUIRED_MODEL_FILES = (
    "calibrated_model.joblib",
    "feature_cols.json",
    "current_elo.json",
)
MIN_BOOTSTRAP_GAMES = 100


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


def bootstrap_model(api_url: str, model_dir: Path) -> None:
    """Pobiera zakończone mecze NBA z backendu i trenuje początkowy model w model_dir."""
    LOG.info("Brak plików modelu w %s — uruchamianie bootstrapu z %s...", model_dir, api_url)
    raw_df = fetch_nba_info_from_server(backend_url=api_url)
    games_df, feature_cols, current_elo = prepare_training_data(raw_df)
    if len(games_df) < MIN_BOOTSTRAP_GAMES:
        raise ValueError(
            f"Za mało historycznych meczów NBA do treningu ({len(games_df)} < {MIN_BOOTSTRAP_GAMES})"
        )

    processed_ids = sorted(
        {int(match_id) for match_id in raw_df["SERVER_MATCH_ID"].dropna().tolist()}
    )
    model_dir.mkdir(parents=True, exist_ok=True)
    _, metrics = train_model(
        games=games_df,
        feature_cols=feature_cols,
        current_elo=current_elo,
        model_dir=str(model_dir),
        tune=False,
        processed_server_match_ids=processed_ids,
    )
    LOG.info(
        "Zainicjalizowano model NBA w %s (train=%d, test=%d, acc=%.4f, log_loss=%.4f, brier=%.4f)",
        model_dir,
        metrics["train_games"],
        metrics["test_games"],
        metrics["accuracy"],
        metrics["calibrated_log_loss"],
        metrics["brier_score"],
    )


def run_cycle(
    api_url: str,
    model_dir: Path,
    *,
    publish: bool = False,
    bootstrap: bool = False,
    lookback_days: int = 760,
    forecast_days: int = 7,
    n_simulations: int = 10000,
    seed: int = 1,
) -> tuple[int, int]:
    """Wykonuje jeden cykl synchronizacji Elo, prognozowania i opcjonalnej publikacji."""
    if bootstrap and not _model_ready(model_dir):
        bootstrap_model(api_url, model_dir)
    if not _model_ready(model_dir):
        raise FileNotFoundError(
            f"Brak plików modelu w {model_dir}. Użyj --bootstrap lub uruchom train.py"
        )

    model, feature_cols, _ = load_model(str(model_dir))
    server_data = load_server_data(
        elo_path=str(model_dir / "current_elo.json"),
        lookback_days=lookback_days,
        forecast_days=forecast_days,
        backend_url=api_url,
    )

    scheduled_matches = server_data["scheduled_matches"]
    missing_by_team = server_data["missing_by_team"]
    if not scheduled_matches:
        LOG.info("Brak zaplanowanych meczów NBA (SCHEDULED) w oknie %d dni.", forecast_days)
        return 0, 0

    processed = skipped = 0
    for match in scheduled_matches:
        match_id = match["id"]
        try:
            home_abbr = resolve_team_abbr(match["home_name"])
            away_abbr = resolve_team_abbr(match["away_name"])
            missing_home = missing_by_team.get(home_abbr, [])
            missing_away = missing_by_team.get(away_abbr, [])

            feats, covs = build_matchup_features(
                df=server_data["raw_games"],
                current_elo=server_data["current_elo"],
                home_team=home_abbr,
                away_team=away_abbr,
                players_df=server_data["players"],
                missing_home=missing_home,
                missing_away=missing_away,
                match_date=match["match_date"],
            )
            sim_result = run_monte_carlo(
                model=model,
                base_features=feats,
                feature_cols=feature_cols,
                cov_matrices=covs,
                n_simulations=n_simulations,
                seed=seed,
            )
            if publish:
                saved = send_prediction_to_backend(
                    match_id=match_id,
                    mc_result=sim_result,
                    base_features=feats,
                    missing_home=missing_home,
                    missing_away=missing_away,
                    backend_url=api_url,
                )
                LOG.info(
                    "[OK] Mecz #%s (%s vs %s) P(H)=%.2f%% P(A)=%.2f%% OUT_H=%s OUT_A=%s prediction_id=%s",
                    match_id,
                    home_abbr,
                    away_abbr,
                    sim_result["home_win_prob"] * 100.0,
                    sim_result["away_win_prob"] * 100.0,
                    missing_home,
                    missing_away,
                    saved.get("id"),
                )
            else:
                LOG.info(
                    "[DRY-RUN] Mecz #%s (%s vs %s) P(H)=%.2f%% P(A)=%.2f%% OUT_H=%s OUT_A=%s",
                    match_id,
                    home_abbr,
                    away_abbr,
                    sim_result["home_win_prob"] * 100.0,
                    sim_result["away_win_prob"] * 100.0,
                    missing_home,
                    missing_away,
                )
            processed += 1
        except (KeyError, ValueError) as error:
            skipped += 1
            LOG.warning(
                "Pominięto mecz #%s (%s vs %s): %s",
                match_id,
                match.get("home_name"),
                match.get("away_name"),
                error,
            )

    LOG.info(
        "Zakończono cykl NBA: %s=%d | pominięto=%d",
        "wysłano" if publish else "policzono",
        processed,
        skipped,
    )
    return processed, skipped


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
            (os.getenv("BASKETBALL_API_URL") or os.getenv("BACKEND_URL") or "").strip()
            or "http://localhost:3000"
        )
        default_model_dir = Path(
            (os.getenv("BASKETBALL_MODEL_DIR") or "").strip() or str(DEFAULT_MODEL_DIR)
        )
        default_interval = _env_float("BASKETBALL_INTERVAL_SECONDS", 1800.0)
        default_lookback = _env_int("BASKETBALL_LOOKBACK_DAYS", 760)
        default_forecast = _env_int("BASKETBALL_FORECAST_DAYS", 7)
        default_simulations = _env_int("BASKETBALL_SIMULATIONS", 10000)
        default_seed = _env_int("BASKETBALL_SEED", 1)
        default_bootstrap = _env_bool("BASKETBALL_BOOTSTRAP", False)
        default_publish = _env_bool("BASKETBALL_PUBLISH", False)
    except ValueError as error:
        parser.error(str(error))

    parser.add_argument(
        "--api-url",
        default=default_api_url,
        help="Bazowy adres backendu PG (env: BASKETBALL_API_URL / BACKEND_URL)",
    )
    parser.add_argument(
        "--model-dir",
        type=Path,
        default=default_model_dir,
        help="Katalog na pliki modelu i stan Elo (env: BASKETBALL_MODEL_DIR)",
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=default_interval,
        help="Odstęp między cyklami w sekundach (env: BASKETBALL_INTERVAL_SECONDS)",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=default_lookback,
        help="Liczba dni wstecz pobieranych do EWM i Elo (env: BASKETBALL_LOOKBACK_DAYS)",
    )
    parser.add_argument(
        "--forecast-days",
        type=int,
        default=default_forecast,
        help="Horyzont prognozowanych meczów SCHEDULED w dniach (env: BASKETBALL_FORECAST_DAYS)",
    )
    parser.add_argument(
        "--simulations",
        type=int,
        default=default_simulations,
        help="Liczba symulacji Monte Carlo na mecz (env: BASKETBALL_SIMULATIONS)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=default_seed,
        help="Ziarno generatora losowego dla Monte Carlo (env: BASKETBALL_SEED)",
    )
    parser.add_argument("--once", action="store_true", help="Wykonaj jeden cykl i zakończ")

    bootstrap_mode = parser.add_mutually_exclusive_group()
    bootstrap_mode.add_argument(
        "--bootstrap",
        dest="bootstrap",
        action="store_true",
        help="Automatycznie wytrenuj model z danych backendu, gdy brak plików modelu (env: BASKETBALL_BOOTSTRAP)",
    )
    bootstrap_mode.add_argument(
        "--no-bootstrap",
        dest="bootstrap",
        action="store_false",
        help="Wymagaj istniejących plików modelu w --model-dir",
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
        help="Publikuj prognozy do POST /api/v1/predictions (env: BASKETBALL_PUBLISH)",
    )
    parser.set_defaults(bootstrap=default_bootstrap, publish=default_publish)

    args = parser.parse_args(argv)
    if not isfinite(args.interval_seconds) or args.interval_seconds <= 0:
        parser.error("Odstęp między cyklami musi być dodatnią, skończoną liczbą sekund")
    if args.lookback_days < 1 or args.forecast_days < 1 or args.simulations < 1:
        parser.error("--lookback-days, --forecast-days i --simulations muszą być dodatnie")
    return args


def _handle_sigterm(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    def cycle() -> None:
        run_cycle(
            args.api_url,
            args.model_dir,
            publish=args.publish,
            bootstrap=args.bootstrap,
            lookback_days=args.lookback_days,
            forecast_days=args.forecast_days,
            n_simulations=args.simulations,
            seed=args.seed,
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
        LOG.info("Agent NBA zakończył pracę")
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)


if __name__ == "__main__":
    main()
