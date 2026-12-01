"""Archiwizuje przedmeczowe prognozy i ocenia je po rozstrzygnięciu spotkań."""

import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..dataloader import _timestamp
from ..core.model import ModelState
from ..runtime.predict import MODEL_NAME, MODEL_VERSION, MatchPrediction
from .report import ScoreAccumulator
from ..training.train import DATA_DIR


MONITOR_PATH = DATA_DIR / "monitor.sqlite3"
CALIBRATION_BINS = 10
SCHEMA = """
CREATE TABLE IF NOT EXISTS forecasts (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    match_id INTEGER NOT NULL,
    starts_at TEXT NOT NULL,
    predicted_at TEXT NOT NULL,
    team_a_id TEXT NOT NULL,
    team_b_id TEXT NOT NULL,
    probability_a REAL NOT NULL CHECK (probability_a BETWEEN 0 AND 1),
    probability_b REAL NOT NULL CHECK (probability_b BETWEEN 0 AND 1),
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL,
    configuration TEXT NOT NULL,
    model_as_of TEXT NOT NULL,
    UNIQUE (source, match_id, predicted_at, model_name, model_version, configuration)
);
CREATE TABLE IF NOT EXISTS outcomes (
    source TEXT NOT NULL,
    match_id INTEGER NOT NULL,
    starts_at TEXT NOT NULL,
    available_at TEXT NOT NULL,
    first_available_at TEXT NOT NULL,
    team_a_id TEXT NOT NULL,
    team_b_id TEXT NOT NULL,
    winner_team_id TEXT,
    PRIMARY KEY (source, match_id)
);
"""

SAVE_OUTCOME = """
INSERT INTO outcomes (
    source, match_id, starts_at, available_at, first_available_at, team_a_id, team_b_id, winner_team_id
) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (source, match_id) DO UPDATE SET
    starts_at = excluded.starts_at,
    available_at = excluded.available_at,
    first_available_at = min(outcomes.first_available_at, excluded.first_available_at),
    team_a_id = excluded.team_a_id,
    team_b_id = excluded.team_b_id,
    winner_team_id = excluded.winner_team_id
"""

# Przy zmianie terminu obowiązuje zarówno data zapisana przy prognozie,
# jak i start z rozstrzygniętego meczu. Odwrócenie stron nie zmienia tożsamości drużyn.
SELECT_FORECASTS = """
WITH eligible AS (
    SELECT f.*, r.winner_team_id,
           row_number() OVER (PARTITION BY f.match_id ORDER BY f.predicted_at DESC, f.id DESC) AS position
    FROM forecasts f
    JOIN outcomes r ON f.source = r.source AND f.match_id = r.match_id
    WHERE f.source = ? AND r.winner_team_id IS NOT NULL
      AND f.model_as_of <= f.predicted_at
      AND f.predicted_at < f.starts_at AND f.predicted_at < r.starts_at
      AND f.predicted_at < r.first_available_at
      AND (
          (f.team_a_id = r.team_a_id AND f.team_b_id = r.team_b_id) OR
          (f.team_a_id = r.team_b_id AND f.team_b_id = r.team_a_id)
      )
)
SELECT model_name, model_version, configuration, probability_a, team_a_id, winner_team_id
FROM eligible WHERE position = 1 ORDER BY match_id
"""


@dataclass
class CalibrationBin:
    matches: int = 0
    total_probability: float = 0.0
    wins: int = 0


def _utc_iso(value: datetime) -> str:
    """Ujednolica zapis, żeby porównywanie dat w bazie zachowało porządek czasu."""
    if value.utcoffset() is None:
        raise ValueError("Znacznik czasu prognozy musi zawierać strefę")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def archive_cycle(
    path: Path, api_url: str, model: ModelState, predictions: list[MatchPrediction]
) -> None:
    """Dopisuje prognozy oraz synchronizuje wyniki tylko dla śledzonych meczów."""
    if model.as_of is None or model.result_history is None:
        raise ValueError("Monitoring wymaga stanu modelu z historią wyników")
    source = api_url.rstrip("/")
    config = json.dumps(asdict(model.configuration), sort_keys=True, allow_nan=False)
    model_as_of = _utc_iso(model.as_of)
    forecast_rows = []
    for prediction in predictions:
        predicted_at = _utc_iso(prediction.predicted_at)
        starts_at = _utc_iso(prediction.starts_at)
        if not model_as_of <= predicted_at < starts_at:
            raise ValueError(f"Niezgodny czas prognozy meczu {prediction.match_id}")
        forecast_rows.append((
            source, prediction.match_id, starts_at, predicted_at, prediction.team_a_id, prediction.team_b_id,
            prediction.probability_a, prediction.probability_b, MODEL_NAME, MODEL_VERSION, config, model_as_of,
        ))

    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript(SCHEMA)
        connection.executemany("""
            INSERT INTO forecasts (
                source, match_id, starts_at, predicted_at, team_a_id, team_b_id, probability_a,
                probability_b, model_name, model_version, configuration, model_as_of
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (source, match_id, predicted_at, model_name, model_version, configuration) DO NOTHING
            """, forecast_rows)

        tracked = connection.execute("SELECT DISTINCT match_id FROM forecasts WHERE source = ?", (source,))
        for (match_id,) in tracked:
            result = model.result_history.get(str(match_id))
            if result is None:
                # Po anulowaniu mecz przestaje wchodzić do metryk. Zachowujemy
                # pierwszą dostępność wyniku, gdyby PG przywrócił rozstrzygnięcie.
                connection.execute(
                    "UPDATE outcomes SET winner_team_id = NULL WHERE source = ? AND match_id = ?",
                    (source, match_id),
                )
                continue
            available_at = _utc_iso(_timestamp(result["result_available_at"]))
            connection.execute(SAVE_OUTCOME, (
                source, match_id, _utc_iso(_timestamp(result["starts_at"])), available_at, available_at,
                result["team_a_id"], result["team_b_id"], result["winner_team_id"],
            ))


def summarize(path: Path, api_url: str) -> dict:
    """Ocenia najnowszą poprawną prognozę każdego meczu i grupuje metryki według konfiguracji."""
    if not path.exists():
        return {}
    groups = {}
    with closing(sqlite3.connect(path)) as connection:
        for name, version, config, probability, team_a, winner in connection.execute(
            SELECT_FORECASTS, (api_url.rstrip("/"),)
        ):
            key = (name, version, config)
            if key not in groups:
                groups[key] = (ScoreAccumulator(), [CalibrationBin() for _ in range(CALIBRATION_BINS)])
            scores, bins = groups[key]
            won = team_a == winner
            scores.add(probability, won)
            interval = bins[min(CALIBRATION_BINS - 1, int(probability * CALIBRATION_BINS))]
            interval.matches += 1
            interval.total_probability += probability
            interval.wins += int(won)
    return {key: (scores.metrics(), bins) for key, (scores, bins) in groups.items()}


def print_report(path: Path, api_url: str) -> None:
    groups = summarize(path, api_url)
    if not groups:
        print("Brak rozstrzygniętych meczów z prognozą sprzed rozpoczęcia.")
        return
    for (name, version, config), (metrics, bins) in groups.items():
        print(f"{name} {version} | mecze {metrics.matches}")
        print(f"Accuracy {metrics.accuracy:.2%} | Brier {metrics.brier_score:.6f} | "
              f"Log loss {metrics.log_loss:.6f} | Brier skill {metrics.brier_skill_score:.2%}")
        print(f"Konfiguracja {config}")
        print("Kalibracja dla drużyny A")
        for index, interval in enumerate(bins):
            if interval.matches:
                lower = index / CALIBRATION_BINS
                upper = (index + 1) / CALIBRATION_BINS
                closing_bracket = "]" if index == CALIBRATION_BINS - 1 else ")"
                print(
                    f"[{lower:.0%}, {upper:.0%}{closing_bracket} | mecze {interval.matches}"
                    f" | średnia prognoza {interval.total_probability / interval.matches:.2%}"
                    f" | wygrane {interval.wins / interval.matches:.2%}"
                )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=MONITOR_PATH, help="Lokalne archiwum SQLite")
    parser.add_argument("--api-url", default="http://localhost:3000", help="Adres PG zapisany przy prognozach")
    args = parser.parse_args()
    try:
        print_report(args.db, args.api_url)
    except (OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
