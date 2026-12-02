import os
import pandas as pd
import requests

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:3000")
# TODO: Poprawienie plików i branie informacji z serwera a nie lokalnych plikow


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

    resp = requests.post(
        f"{backend_url.rstrip('/')}/api/v1/predictions",
        json=payload,
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()
