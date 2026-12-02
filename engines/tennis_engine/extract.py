import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg

DEFAULT_DB_URL = "postgresql://postgres:postgres@localhost:5432/postgres"
OUTPUT_DIR = Path("data")
CSV_PATH = OUTPUT_DIR / "tennis_matches_raw.csv"


TENNIS_QUERY = """
WITH normalized AS (
    SELECT
        m.id AS match_id,
        c.external_code AS tour,
        m.season,
        m.match_date,
        m.status,
        m.home_participant_id,
        hp.name AS home_name,
        hp.metadata->>'hand' AS home_hand,
        hp.metadata->>'ioc' AS home_ioc,
        m.away_participant_id,
        ap.name AS away_name,
        ap.metadata->>'hand' AS away_hand,
        ap.metadata->>'ioc' AS away_ioc,
        m.home_score AS home_sets,
        m.away_score AS away_sets,
        m.winner,
        COALESCE(m.match_details->'Tennis', m.match_details) AS details
    FROM matches m
    INNER JOIN competitions c ON c.id = m.competition_id
    INNER JOIN participants hp ON hp.id = m.home_participant_id
    INNER JOIN participants ap ON ap.id = m.away_participant_id
    WHERE c.sport = %s
)
SELECT
    match_id,
    tour,
    season,
    match_date,
    status,
    home_participant_id,
    home_name,
    home_hand,
    home_ioc,
    away_participant_id,
    away_name,
    away_hand,
    away_ioc,
    home_sets,
    away_sets,
    winner,
    details->>'surface' AS surface,
    (details->>'best_of')::INT AS best_of,
    (details->>'home_aces')::INT AS home_aces,
    (details->>'away_aces')::INT AS away_aces,
    details->'sets' AS sets_json
FROM normalized
ORDER BY match_date ASC, match_id ASC;
"""


"""Zamienia tablicę par setów [[6, 4], [7, 6]] na krotkę statystyk numerycznych."""
def extract_set_stats(sets_raw: list | str | None) -> tuple[float, float, float, float]:
    if sets_raw is None:
        return (np.nan, np.nan, np.nan, np.nan)

    if isinstance(sets_raw, str):
        sets_list = json.loads(s=sets_raw)
    else:
        sets_list = sets_raw

    if not sets_list:
        return (np.nan, np.nan, np.nan, np.nan)

    home_games = 0
    away_games = 0
    home_tb_won = 0
    away_tb_won = 0

    for h_g, a_g in sets_list:
        home_games += int(h_g)
        away_games += int(a_g)

        if h_g == 7 and a_g == 6:
            home_tb_won += 1
        elif h_g == 6 and a_g == 7:
            away_tb_won += 1

    return (
        float(home_games),
        float(away_games),
        float(home_tb_won),
        float(away_tb_won),
    )



"""Łączy się z PostgreSQL, wykonuje zapytanie i zwraca DataFrame."""
def fetch_tennis_from_db(db_url: str) -> pd.DataFrame:
    with psycopg.connect(conninfo=db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query=TENNIS_QUERY, params=("TENNIS",))
            rows = cur.fetchall()
            col_names = [desc[0] for desc in cur.description]

    df = pd.DataFrame(data=rows, columns=col_names)
    if df.empty:
        return df

    df["match_date"] = pd.to_datetime(arg=df["match_date"], utc=True)

    set_stats = df["sets_json"].apply(func=extract_set_stats)
    df[["home_games", "away_games", "home_tb_won", "away_tb_won"]] = pd.DataFrame(
        data=set_stats.tolist(),
        index=df.index,
    )

    df = df.drop(columns=["sets_json"])
    return df


if __name__ == "__main__":
    database_url = os.getenv(key="DATABASE_URL", default=DEFAULT_DB_URL)

    # 1. Pobranie z bazy i zapis lokalnego zrzutu CSV
    raw_df = fetch_tennis_from_db(db_url=database_url)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    raw_df.to_csv(path_or_buf=CSV_PATH, index=False)
    print(f"Zapisano {len(raw_df)} meczów do pliku: {CSV_PATH}")

    # 2. Demonstracja przejścia z CSV na czyste tablice NumPy gotowe pod XGBoost
    loaded_df = pd.read_csv(filepath_or_buffer=CSV_PATH)
    finished_df = loaded_df[loaded_df["status"] == "FINISHED"].copy()

    # Etykieta binarna: 1 gdy wygrał HOME, 0 gdy wygrał AWAY
    y: np.ndarray = np.where(finished_df["winner"] == "HOME", 1, 0).astype(dtype=np.int32)

    finished_df["is_atp"] = (finished_df["tour"] == "ATP").astype(dtype=np.float32)
    feature_cols = ["is_atp", "best_of"]

    X: np.ndarray = finished_df[feature_cols].to_numpy(dtype=np.float32)
    print(f"Kształt macierzy X: {X.shape} (typ: {X.dtype})")
    print(f"Kształt wektora y:  {y.shape} (typ: {y.dtype}, średnia wygranych HOME: {y.mean():.4f})")
