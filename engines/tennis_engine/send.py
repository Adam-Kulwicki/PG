import argparse
import json
import os
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import psycopg
import requests

from prepare_data import build_matchup_features, load_player_state

DEFAULT_BACKEND_URL = os.getenv(key="BACKEND_URL", default="http://localhost:3000")
DEFAULT_DB_URL = os.getenv(
    key="DATABASE_URL",
    default="postgres://postgres:password@localhost:5432/sports_db",
)

DATA_DIR = Path("data")
MODELS_DIR = Path("models")
TRAIN_CSV_PATH = DATA_DIR / "tennis_train_features.csv"
MODEL_PATH = MODELS_DIR / "calibrated_model.joblib"
FEATURE_COLS_PATH = MODELS_DIR / "feature_cols.json"
PLAYER_STATE_PATH = MODELS_DIR / "player_state.json"

MIN_MATCHES_THRESHOLD = 5
TEST_SPLIT_START_FRAC = 0.60 + 0.10 + 0.15  # 85% -> pierwsze 85% było użyte do treningu/val/kalibracji

# Zabezpieczenie skrajnych prawdopodobieństw (chroni kalkulator kursów przed dzieleniem przez ~0)
MIN_PROB = 0.01
MAX_PROB = 0.99

# Zapytanie SQL pobierające nadchodzące mecze tenisowe (status = 'SCHEDULED')
SCHEDULED_TENNIS_QUERY = """
WITH normalized AS (
    SELECT
        m.id AS match_id,
        c.external_code AS tour,
        m.match_date,
        hp.name AS home_name,
        ap.name AS away_name,
        COALESCE(m.match_details->'Tennis', m.match_details) AS details
    FROM matches m
    INNER JOIN competitions c ON c.id = m.competition_id
    INNER JOIN participants hp ON hp.id = m.home_participant_id
    INNER JOIN participants ap ON ap.id = m.away_participant_id
    WHERE c.sport = %s
      AND m.status = %s
)
SELECT
    match_id,
    tour,
    match_date,
    home_name,
    away_name,
    COALESCE(details->>'surface', 'Unknown') AS surface
FROM normalized
ORDER BY match_date ASC, match_id ASC;
"""


"""Odwraca wektor cech z perspektywy (HOME vs AWAY) na (AWAY vs HOME).

W tenisie nie ma własnego boiska, a role HOME/AWAY są przypisane umownie.
Odwrócenie perspektywy pozwala zapytać model o ten sam mecz z obu stron
i uśrednić wynik, co usuwa drobny błąd asymetrii drzew decyzyjnych.
"""
def flip_features_perspective(feats: pd.Series) -> pd.Series:
    flipped = feats.copy()

    # 1. Cechy indywidualne stron zamieniamy miejscami (HOME <-> AWAY)
    swap_pairs = (
        ("ELO_HOME", "ELO_AWAY"),
        ("DAYS_REST_HOME", "DAYS_REST_AWAY"),
        ("FATIGUE_GAMES_14D_HOME", "FATIGUE_GAMES_14D_AWAY"),
    )
    for col_home, col_away in swap_pairs:
        flipped[col_home] = feats[col_away]
        flipped[col_away] = feats[col_home]

    # 2. Cechy różnicowe (HOME - AWAY) po zamianie stron zmieniają znak na przeciwny
    negate_cols = (
        "DIFF_ELO",
        "DIFF_SURFACE_ELO",
        "DIFF_EXPERIENCE_LOG",
        "DIFF_WINRATE_LAST5",
        "DIFF_WINRATE_LAST15",
        "DIFF_GAMES_WON_PCT_15",
        "DIFF_TIEBREAK_WINRATE_15",
        "DIFF_DAYS_REST",
        "DIFF_FATIGUE_GAMES_14D",
        "H2H_WIN_DIFF",
    )
    for col in negate_cols:
        flipped[col] = -float(feats[col])

    # 3. Prawdopodobieństwo z wzoru Elo dla przeciwnej strony to dopełnienie do 1.0
    flipped["ELO_WIN_PROB_HOME"] = 1.0 - float(feats["ELO_WIN_PROB_HOME"])

    # Cechy niezmiennicze (IS_ATP_TOUR, H2H_MATCHES_TOTAL) pozostają bez zmian
    return flipped



"""Wylicza symetryczne prawdopodobieństwa wygranej HOME i AWAY w jednym wywołaniu modelu."""
def predict_symmetric(
    model,
    feats: pd.Series,
    feature_cols: list[str],
) -> dict[str, float]:
    flipped = flip_features_perspective(feats=feats)

    # Pakujemy oba warianty meczu w jedną macierz (2, 19) typu float32 
    X_pair = np.vstack(
        tup=[
            feats[feature_cols].to_numpy(dtype=np.float32),
            flipped[feature_cols].to_numpy(dtype=np.float32),
        ]
    )

    # Kolumna [:, 1] to prawdopodobieństwo wygranej gracza wpisanego na pozycji HOME
    probs = model.predict_proba(X=X_pair)[:, 1]
    prob_forward = float(probs[0])        # P(HOME wygrywa | układ HOME vs AWAY)
    prob_swapped = 1.0 - float(probs[1])  # 1 - P(AWAY wygrywa | układ AWAY vs HOME)

    # Uśredniamy obie perspektywy, przycinamy do bezpiecznego zakresu i zaokrąglamy do DECIMAL(5,4)
    prob_sym_raw = 0.5 * (prob_forward + prob_swapped)
    prob_home = round(float(np.clip(a=prob_sym_raw, a_min=MIN_PROB, a_max=MAX_PROB)), 4)
    prob_away = round(1.0 - prob_home, 4)

    return {
        "prob_home": prob_home,
        "prob_draw": 0.0,
        "prob_away": prob_away,
        "prob_forward": round(prob_forward, 4),
        "prob_swapped": round(prob_swapped, 4),
        "symmetry_delta": round(abs(prob_forward - prob_swapped), 4),
    }


"""Pobiera z PostgreSQL listę nadchodzących meczów tenisa (status = SCHEDULED)."""
def fetch_scheduled_matches(db_url: str) -> pd.DataFrame:
    with psycopg.connect(conninfo=db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query=SCHEDULED_TENNIS_QUERY, params=("TENNIS", "SCHEDULED"))
            rows = cur.fetchall()
            col_names = [desc[0] for desc in cur.description]

    df = pd.DataFrame(data=rows, columns=col_names)
    if not df.empty:
        df["match_date"] = pd.to_datetime(arg=df["match_date"], utc=True)
    return df


"""Wczytuje WYŁĄCZNIE nietknięty zbiór testowy (ostatnie 15% historii) pod backtester.

Dzięki zachowaniu identycznego odcięcia czasowego jak w train.py mamy gwarancję,
że w backtesterze model typuje mecze, których nigdy wcześniej nie widział na treningu.
"""
def load_backtest_matches(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(filepath_or_buffer=csv_path)
    df["MATCH_DATE"] = pd.to_datetime(arg=df["MATCH_DATE"], utc=True)
    df = df.sort_values(by=["MATCH_DATE", "MATCH_ID"], ascending=True).reset_index(
        drop=True
    )
    df = df[df["MIN_MATCHES_PLAYED"] >= MIN_MATCHES_THRESHOLD].reset_index(drop=True)

    test_start_idx = int(len(df) * TEST_SPLIT_START_FRAC)
    return df.iloc[test_start_idx:].copy().reset_index(drop=True)



"""Składa obiekt JSON zgodny z CreatePredictionDto w backend/src/api/predictions.rs."""
def build_prediction_payload(
    match_id: int,
    pred: dict[str, float],
    feats: pd.Series,
    model_name: str,
    model_version: str,
) -> dict:
    extra_metrics = {
        "elo_home": round(float(feats["ELO_HOME"]), 1),
        "elo_away": round(float(feats["ELO_AWAY"]), 1),
        "diff_elo": round(float(feats["DIFF_ELO"]), 1),
        "diff_surface_elo": round(float(feats["DIFF_SURFACE_ELO"]), 1),
        "elo_win_prob_home": round(float(feats["ELO_WIN_PROB_HOME"]), 4),
        "prob_forward": pred["prob_forward"],
        "prob_swapped": pred["prob_swapped"],
        "symmetry_delta": pred["symmetry_delta"],
    }

    return {
        "match_id": int(match_id),
        "model_name": model_name,
        "model_version": model_version,
        "prob_home": pred["prob_home"],
        "prob_draw": pred["prob_draw"],
        "prob_away": pred["prob_away"],
        "extra_metrics": extra_metrics,
    }


"""Wysyła pojedynczą predykcję na POST /api/v1/predictions i zwraca zapisany rekord."""
def send_prediction_to_backend(
    session: requests.Session,
    payload: dict,
    backend_url: str = DEFAULT_BACKEND_URL,
    timeout: float = 10.0,
) -> dict:
    url = f"{backend_url.rstrip('/')}/api/v1/predictions"
    resp = session.post(url=url, json=payload, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


"""Ładuje model, generuje predykcje dla wybranego trybu i wysyła je do backendu."""
def run_pipeline(
    mode: str,
    backend_url: str,
    db_url: str,
    model_name: str,
    model_version: str,
    limit: int | None,
    dry_run: bool,
) -> None:
    model = joblib.load(filename=MODEL_PATH)
    feature_cols: list[str] = json.loads(
        s=FEATURE_COLS_PATH.read_text(encoding="utf-8")
    )

    # Przygotowujemy listę par (match_id, pd.Series z cechami, opis_tekstowy_do_logów)
    items: list[tuple[int, pd.Series, str]] = []

    if mode == "scheduled":
        state = load_player_state(path=PLAYER_STATE_PATH)
        scheduled_df = fetch_scheduled_matches(db_url=db_url)
        if limit is not None:
            scheduled_df = scheduled_df.head(n=limit)

        if scheduled_df.empty:
            print("Brak nadchodzących meczów TENNIS ze statusem SCHEDULED w bazie.")
            return

        for row in scheduled_df.itertuples(index=False):
            feats = build_matchup_features(
                state=state,
                home_name=row.home_name,
                away_name=row.away_name,
                tour=row.tour,
                surface=row.surface,
                match_date=row.match_date,
            )
            label = f"{row.tour} | {row.home_name} vs {row.away_name} ({row.match_date.strftime('%Y-%m-%d')})"
            items.append((int(row.match_id), feats, label))

    elif mode == "backtest":
        test_df = load_backtest_matches(csv_path=TRAIN_CSV_PATH)
        if limit is not None:
            test_df = test_df.head(n=limit)

        for _, row in test_df.iterrows():
            feats = row[feature_cols].astype(dtype=np.float32)
            label = f"{row['TOUR']} | match_id={int(row['MATCH_ID'])} ({row['MATCH_DATE'].strftime('%Y-%m-%d')})"
            items.append((int(row["MATCH_ID"]), feats, label))

    print(
        f"Tryb: {mode.upper()} | Do wysłania: {len(items)} meczów "
        f"| Model: {model_name} v{model_version} | dry_run={dry_run}"
    )

    sent_ok = 0
    errors = 0

    # Jedna sesja requests.Session utrzymuje połączenie TCP (HTTP keep-alive),
    # co przyspiesza wysyłkę setek meczów w trybie backtest kilkukrotnie.
    with requests.Session() as session:
        for idx, (match_id, feats, label) in enumerate(items, start=1):
            pred = predict_symmetric(
                model=model,
                feats=feats,
                feature_cols=feature_cols,
            )
            payload = build_prediction_payload(
                match_id=match_id,
                pred=pred,
                feats=feats,
                model_name=model_name,
                model_version=model_version,
            )

            if dry_run:
                print(
                    f"  [DRY-RUN {idx:4d}/{len(items)}] {label} -> "
                    f"P(H)={payload['prob_home']:.4f} / P(A)={payload['prob_away']:.4f} "
                    f"(delta_sym={pred['symmetry_delta']:.4f})"
                )
                sent_ok += 1
                continue

            try:
                send_prediction_to_backend(
                    session=session,
                    payload=payload,
                    backend_url=backend_url,
                )
                sent_ok += 1
                # Wypisujemy postęp co 100 meczów (albo dla każdego, gdy wysyłamy mało meczów)
                if len(items) <= 20 or idx % 100 == 0 or idx == len(items):
                    print(
                        f"  [OK {idx:4d}/{len(items)}] {label} -> "
                        f"P(H)={payload['prob_home']:.4f} / P(A)={payload['prob_away']:.4f}"
                    )
            except requests.RequestException as exc:
                errors += 1
                print(f"  [BŁĄD] match_id={match_id} ({label}): {exc}")

    print(f"\nZakończono: wysłano poprawnie={sent_ok}, błędy={errors}.")


"""Definiuje parametry wiersza poleceń pozwalające sterować trybem i limitem wysyłki."""
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Wysyła skalibrowane, symetryczne predykcje XGBoost (TENNIS) do backendu."
    )
    parser.add_argument(
        "--mode",
        choices=["scheduled", "backtest"],
        default="scheduled",
        help="scheduled = nadchodzące mecze z bazy; backtest = nietknięty zbiór testowy FINISHED",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Opcjonalny limit liczby wysyłanych meczów (np. --limit 5 do szybkiego testu)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Tylko policz i wypisz predykcje w terminalu bez wysyłania żądań POST",
    )
    parser.add_argument(
        "--backend-url",
        default=DEFAULT_BACKEND_URL,
        help=f"Adres bazowy API backendu (domyślnie: {DEFAULT_BACKEND_URL})",
    )
    parser.add_argument(
        "--db-url",
        default=DEFAULT_DB_URL,
        help="Ciąg połączeniowy PostgreSQL używany w trybie scheduled",
    )
    parser.add_argument(
        "--model-name",
        default="XGBoost_Tennis",
        help="Nazwa modelu rejestrowana w tabeli prediction_models",
    )
    parser.add_argument(
        "--model-version",
        default="1.0",
        help="Wersja modelu rejestrowana w tabeli prediction_models",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run_pipeline(
        mode=args.mode,
        backend_url=args.backend_url,
        db_url=args.db_url,
        model_name=args.model_name,
        model_version=args.model_version,
        limit=args.limit,
        dry_run=args.dry_run,
    )