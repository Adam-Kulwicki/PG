import os
import time
import pandas as pd
import requests

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:3000")
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = (10, 30)
DEFAULT_MAX_RETRIES = 5

# Współdzielona sesja HTTP keep-alive — utrzymuje jedno połączenie TCP między kolejnymi POST-ami.
_HTTP_SESSION: requests.Session | None = None


def _get_session() -> requests.Session:
    global _HTTP_SESSION
    if _HTTP_SESSION is None:
        _HTTP_SESSION = requests.Session()
    return _HTTP_SESSION


def _reset_session() -> None:
    global _HTTP_SESSION
    if _HTTP_SESSION is not None:
        _HTTP_SESSION.close()
        _HTTP_SESSION = None


# Wysyłanie do backendu wyniku
def send_prediction_to_backend(
    match_id: int,
    mc_result: dict,
    base_features: pd.Series | None = None,
    missing_home: list[str] | None = None,
    missing_away: list[str] | None = None,
    model_name: str = "XGBoost_MonteCarlo_NBA",
    model_version: str = "1.0",
    backend_url: str = BACKEND_URL,
    session: requests.Session | None = None,
    timeout: tuple[float, float] | float = DEFAULT_TIMEOUT,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> dict:
    extra = {
        "home_ci_80": mc_result["home_ci_80"],
        "away_ci_80": mc_result["away_ci_80"],
        "uncertainty_spread": mc_result["uncertainty_spread"],
    }

    if base_features is not None:
        extra["elo_home"] = round(float(base_features["ELO_HOME"]), 1)
        extra["elo_away"] = round(float(base_features["ELO_AWAY"]), 1)
        extra["diff_elo"] = round(float(base_features["DIFF_ELO"]), 1)

    if missing_home is not None:
        extra["missing_home"] = missing_home
    if missing_away is not None:
        extra["missing_away"] = missing_away

    payload = {
        "match_id": int(match_id),
        "model_name": model_name,
        "model_version": model_version,
        "prob_home": mc_result["home_win_prob"],
        "prob_draw": 0.0,
        "prob_away": mc_result["away_win_prob"],
        "extra_metrics": extra,
    }

    url = f"{backend_url.rstrip('/')}/api/v1/predictions"
    attempts = max(1, int(max_retries))

    for attempt in range(1, attempts + 1):
        active_session = session if session is not None else _get_session()
        try:
            resp = active_session.post(url, json=payload, timeout=timeout)
            if resp.status_code in RETRYABLE_STATUS_CODES and attempt < attempts:
                delay = min(2 ** (attempt - 1), 30)
                print(
                    f"[WARN] Mecz #{match_id}: HTTP {resp.status_code} "
                    f"(próba {attempt}/{attempts}) — ponawiam za {delay}s..."
                )
                time.sleep(delay)
                continue
            resp.raise_for_status()
            return resp.json()
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as err:
            if session is None:
                _reset_session()
            if attempt >= attempts:
                raise
            delay = min(2 ** (attempt - 1), 30)
            print(
                f"[WARN] Mecz #{match_id}: {type(err).__name__} "
                f"(próba {attempt}/{attempts}) — ponawiam za {delay}s..."
            )
            time.sleep(delay)

    raise RuntimeError(f"Nie udało się wysłać predykcji dla meczu #{match_id}")
