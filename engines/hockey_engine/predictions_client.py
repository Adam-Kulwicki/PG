"""Wysyłanie prognoz do backendu: POST /api/v1/predictions.

Format zgodny z backend/README_backend.md. Backend sam wylicza kursy
z prawdopodobieństw i marży BOOKMAKER_MARGIN.

UWAGA: backend nie obsługuje jeszcze hokeja (brak sportu HOCKEY w migracjach,
MatchDetails i ingeście). Dopóki ktoś go nie doda, ten moduł służy tylko
do zbudowania i sprawdzenia payloadu (build_payload).

match_id musi być ID meczu z bazy backendu (nie ID z API NHL). Mapowanie
ID NHL -> ID backendu trzeba będzie ustalić, gdy powstanie ingest hokeja
(prawdopodobnie przez external_ids meczu).
"""

from __future__ import annotations

import json
from urllib.request import Request, urlopen


MODEL_NAME = "hockey_elo"
MODEL_VERSION = "0.1"


def build_payload(
    match_id: int,
    prob_home: float,
    prob_draw: float,
    prob_away: float,
    extra_metrics: dict | None = None,
) -> dict:
    """Buduje JSON prognozy i sprawdza te same warunki co backend."""
    probs = (prob_home, prob_draw, prob_away)
    if any(not 0.0 <= p <= 1.0 for p in probs):
        raise ValueError("Każde prawdopodobieństwo musi być w przedziale [0, 1]")
    if abs(sum(probs) - 1.0) > 0.01:
        raise ValueError("Suma prawdopodobieństw musi wynosić 1.0 ± 0.01")
    return {
        "match_id": int(match_id),
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "prob_home": round(prob_home, 4),
        "prob_draw": round(prob_draw, 4),
        "prob_away": round(prob_away, 4),
        "extra_metrics": extra_metrics or {},
    }


def send_prediction(backend_url: str, payload: dict) -> dict:
    """Wysyła prognozę, np. backend_url = "http://localhost:8080"."""
    request = Request(
        f"{backend_url.rstrip('/')}/api/v1/predictions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)
