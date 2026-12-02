from collections import deque
import json
import math
from pathlib import Path
import unicodedata

import numpy as np
import pandas as pd

DATA_DIR = Path("data")
MODELS_DIR = Path("models")
RAW_CSV_PATH = DATA_DIR / "tennis_matches_raw.csv"
TRAIN_CSV_PATH = DATA_DIR / "tennis_train_features.csv"
FEATURE_COLS_PATH = MODELS_DIR / "feature_cols.json"
PLAYER_STATE_PATH = MODELS_DIR / "player_state.json"

# hiperparametry inżynierii cech
KNOWN_SURFACES = ("Hard", "Clay", "Grass", "Carpet")
INITIAL_ELO = 1500.0
SURFACE_PRIOR_MATCHES = 10.0                          # Po ilu meczach na nawierzchni jej Elo waży 50% (reszta to Elo ogólne)
MAX_REST_DAYS = 60.0                                 
DEFAULT_REST_DAYS = 30.0
WORKLOAD_WINDOW_DAYS = 14                             # Okno czasowe (w dniach), z którego sumujemy gemy jako miarę zmęczenia
FALLBACK_MATCH_GAMES = 22.0                           # Typowa liczba gemów w meczu (używana tylko gdy w bazie brak rozpisanych setów)



FEATURE_COLS = [
    "IS_ATP_TOUR",              # 1.0 dla turniejów męskich (ATP), 0.0 dla kobiecych (WTA)

    "ELO_HOME",
    "ELO_AWAY",
    "DIFF_ELO",
    "ELO_WIN_PROB_HOME",
    "DIFF_SURFACE_ELO",

    "DIFF_EXPERIENCE_LOG",      # Różnica doświadczenia: ln(1 + mecze_HOME) - ln(1 + mecze_AWAY)

    "DIFF_WINRATE_LAST5",
    "DIFF_WINRATE_LAST15",
    "DIFF_GAMES_WON_PCT_15",
    "DIFF_TIEBREAK_WINRATE_15",

    "DAYS_REST_HOME",
    "DAYS_REST_AWAY",
    "DIFF_DAYS_REST",
    "FATIGUE_GAMES_14D_HOME",
    "FATIGUE_GAMES_14D_AWAY",
    "DIFF_FATIGUE_GAMES_14D",

    "H2H_WIN_DIFF",
    "H2H_MATCHES_TOTAL",
]


def normalize_player_key(name: str, tour: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(name))
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    clean_name = " ".join(ascii_only.lower().strip().split())
    return f"{str(tour).upper()}::{clean_name}"


def default_player_state() -> dict:
    return {
        "elo": INITIAL_ELO,                                  # Startowe Elo ogólne (1500)
        "surface_elo": {s: INITIAL_ELO for s in KNOWN_SURFACES},  # Osobne Elo dla Hard/Clay/Grass/Carpet
        "surface_matches": {s: 0 for s in KNOWN_SURFACES},   # Licznik meczów na każdej nawierzchni
        "matches_played": 0,                                 # Łączna liczba rozegranych meczów w bazie
        "last_match_date": None,                             # Data ostatniego meczu (do liczenia odpoczynku)
        "recent_matches": deque(),                           # Kolejka (data, gemy) z ostatnich 14 dni
        "ewm_win_5": 0.5,                                    # Krótka forma wygranych (startowo neutralne 50%)
        "ewm_win_15": 0.5,                                   # Dłuższa forma wygranych (startowo 50%)
        "ewm_game_pct_15": 0.5,                              # Procent wygrywanych gemów (startowo 50%)
        "ewm_tb_win_15": 0.5,                                # Procent wygrywanych tie-breaków (startowo 50%)
    }












def make_h2h_key(key_a: str, key_b: str) -> tuple[str, bool]:
    if key_a <= key_b:
        return f"{key_a}|||{key_b}", True
    return f"{key_b}|||{key_a}", False


def expected_win_prob(elo_a: float, elo_b: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((elo_b - elo_a) / 400.0))

# Siła zmiany rankingu po jednym meczu (FiveThirtyEight)
def dynamic_k_factor(matches_played: int) -> float:
    return 250.0 / ((matches_played + 5.0) ** 0.4)

# elo + surface elo
def blended_surface_elo(player: dict, surface: str) -> float:
    if surface not in KNOWN_SURFACES:
        return float(player["elo"])

    n_surf = player["surface_matches"][surface]
    weight = n_surf / (n_surf + SURFACE_PRIOR_MATCHES)
    return weight * player["surface_elo"][surface] + (1.0 - weight) * player["elo"]


def update_ewm(prev_val: float, new_val: float, span: int) -> float:
    alpha = 2.0 / (span + 1.0)
    return alpha * new_val + (1.0 - alpha) * prev_val

# Dni odpoczynku + suma gemow z ostantich 14 dni
def compute_rest_and_workload(player: dict, match_date: pd.Timestamp) -> tuple[float, float]:
    last_date = player["last_match_date"]

    if last_date is None:
        days_rest = DEFAULT_REST_DAYS
    else:
        delta_days = (match_date - last_date).total_seconds() / 86400.0
        days_rest = float(np.clip(a=delta_days, a_min=0.0, a_max=MAX_REST_DAYS))

    games_14d = 0.0
    for past_date, past_games in player["recent_matches"]:
        age_days = (match_date - past_date).total_seconds() / 86400.0
        if 0.0 <= age_days <= WORKLOAD_WINDOW_DAYS:
            games_14d += past_games

    return days_rest, games_14d











def compute_match_features(
    home_state: dict,
    away_state: dict,
    h2h_home_wins: int,
    h2h_away_wins: int,
    tour: str,
    surface: str,
    match_date: pd.Timestamp,
) -> dict[str, float]:
    elo_h = float(home_state["elo"])
    elo_a = float(away_state["elo"])
    surf_elo_h = blended_surface_elo(home_state, surface)
    surf_elo_a = blended_surface_elo(away_state, surface)

    rest_h, games_14d_h = compute_rest_and_workload(home_state, match_date)
    rest_a, games_14d_a = compute_rest_and_workload(away_state, match_date)

    return {
        "IS_ATP_TOUR": 1.0 if str(tour).upper() == "ATP" else 0.0,
        "ELO_HOME": elo_h,
        "ELO_AWAY": elo_a,
        "DIFF_ELO": elo_h - elo_a,
        "ELO_WIN_PROB_HOME": expected_win_prob(elo_h, elo_a),
        "DIFF_SURFACE_ELO": surf_elo_h - surf_elo_a,
        "DIFF_EXPERIENCE_LOG": math.log1p(home_state["matches_played"])
        - math.log1p(away_state["matches_played"]),
        "DIFF_WINRATE_LAST5": home_state["ewm_win_5"] - away_state["ewm_win_5"],
        "DIFF_WINRATE_LAST15": home_state["ewm_win_15"] - away_state["ewm_win_15"],
        "DIFF_GAMES_WON_PCT_15": home_state["ewm_game_pct_15"] - away_state["ewm_game_pct_15"],
        "DIFF_TIEBREAK_WINRATE_15": home_state["ewm_tb_win_15"] - away_state["ewm_tb_win_15"],
        "DAYS_REST_HOME": rest_h,
        "DAYS_REST_AWAY": rest_a,
        "DIFF_DAYS_REST": rest_h - rest_a,
        "FATIGUE_GAMES_14D_HOME": games_14d_h,
        "FATIGUE_GAMES_14D_AWAY": games_14d_a,
        "DIFF_FATIGUE_GAMES_14D": games_14d_h - games_14d_a,
        "H2H_WIN_DIFF": float(h2h_home_wins - h2h_away_wins),
        "H2H_MATCHES_TOTAL": float(h2h_home_wins + h2h_away_wins),
    }


def update_states_after_match(
    home_state: dict,
    away_state: dict,
    h2h_map: dict[str, list[int]],
    home_key: str,
    away_key: str,
    home_won: bool,
    surface: str,
    match_date: pd.Timestamp,
    home_games: float,
    away_games: float,
    home_tb_won: float,
    away_tb_won: float,
) -> None:
    outcome_h = 1.0 if home_won else 0.0
    outcome_a = 1.0 - outcome_h

    has_games = not (pd.isna(home_games) or pd.isna(away_games))
    total_games = float(home_games + away_games) if has_games else 0.0
    if total_games > 0.0:
        margin_ratio = abs(float(home_games) - float(away_games)) / total_games
        mov_mult = 1.0 + 0.3 * margin_ratio
        workload_games = total_games
    else:
        mov_mult = 1.0
        workload_games = FALLBACK_MATCH_GAMES

    # 1. Aktualizacja Elo ogólnego na podstawie niespodzianki (wynik - oczekiwana szansa)
    prob_h = expected_win_prob(home_state["elo"], away_state["elo"])
    k_h = dynamic_k_factor(home_state["matches_played"]) * mov_mult
    k_a = dynamic_k_factor(away_state["matches_played"]) * mov_mult
    home_state["elo"] += k_h * (outcome_h - prob_h)
    away_state["elo"] += k_a * (outcome_a - (1.0 - prob_h))

    # 2. Aktualizacja Elo nawierzchniowego (wyłącznie gdy znamy nawierzchnię kortu)
    if surface in KNOWN_SURFACES:
        surf_prob_h = expected_win_prob(
            home_state["surface_elo"][surface],
            away_state["surface_elo"][surface],
        )
        ks_h = dynamic_k_factor(home_state["surface_matches"][surface]) * mov_mult
        ks_a = dynamic_k_factor(away_state["surface_matches"][surface]) * mov_mult
        home_state["surface_elo"][surface] += ks_h * (outcome_h - surf_prob_h)
        away_state["surface_elo"][surface] += ks_a * (outcome_a - (1.0 - surf_prob_h))
        home_state["surface_matches"][surface] += 1
        away_state["surface_matches"][surface] += 1

    # 3. Aktualizacja średnich kroczących EWM oraz okna zmęczenia dla obu zawodników
    for state, outcome, g_won, tb_won in (
        (home_state, outcome_h, home_games, home_tb_won),
        (away_state, outcome_a, away_games, away_tb_won),
    ):
        state["matches_played"] += 1
        state["ewm_win_5"] = update_ewm(state["ewm_win_5"], outcome, span=5)
        state["ewm_win_15"] = update_ewm(state["ewm_win_15"], outcome, span=15)

        # Udział wygranych gemów w tym meczu aktualizujemy tylko jeśli znamy liczbę gemów
        if total_games > 0.0:
            state["ewm_game_pct_15"] = update_ewm(
                state["ewm_game_pct_15"],
                float(g_won) / total_games,
                span=15,
            )

        # Skuteczność w tie-breakach aktualizujemy tylko jeśli w meczu padł przynajmniej jeden tie-break
        if not (pd.isna(home_tb_won) or pd.isna(away_tb_won)):
            total_tb = float(home_tb_won + away_tb_won)
            if total_tb > 0.0:
                state["ewm_tb_win_15"] = update_ewm(
                    state["ewm_tb_win_15"],
                    float(tb_won) / total_tb,
                    span=15,
                )

        # Zapisujemy datę meczu i dopisujemy dzisiejsze gemy na koniec kolejki zmęczenia
        state["last_match_date"] = match_date
        state["recent_matches"].append((match_date, workload_games))

        # Usuwamy z początku kolejki mecze starsze niż 14 dni, żeby plik JSON nie puchł
        while state["recent_matches"]:
            oldest_date, _ = state["recent_matches"][0]
            if (match_date - oldest_date).total_seconds() / 86400.0 > WORKLOAD_WINDOW_DAYS:
                state["recent_matches"].popleft()
            else:
                break

    # 4. Aktualizacja bilansu bezpośrednich spotkań (H2H)
    h2h_key, home_is_first = make_h2h_key(home_key, away_key)
    record = h2h_map.setdefault(h2h_key, [0, 0])
    if home_won:
        record[0 if home_is_first else 1] += 1
    else:
        record[1 if home_is_first else 0] += 1











def prepare_training_dataset(raw_df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = raw_df.copy()

    # Konwertujemy kolumnę z datą na jednolity typ UTC, aby bezpiecznie odejmować daty
    df["match_date"] = pd.to_datetime(arg=df["match_date"], utc=True)

    # Do treningu i aktualizacji Elo bierzemy wyłącznie zakończone mecze z jasnym zwycięzcą
    df = df[(df["status"] == "FINISHED") & (df["winner"].isin(["HOME", "AWAY"]))]

    # Sortowanie rosnące po dacie (i match_id dla remisów czasowych) to podstawa braku wycieku z przyszłości
    df = df.sort_values(by=["match_date", "match_id"], ascending=True).reset_index(drop=True)

    players: dict[str, dict] = {}
    h2h_map: dict[str, list[int]] = {}
    feature_rows: list[dict] = []

    for row in df.itertuples(index=False):
        # Mapujemy nazwiska obu stron na znormalizowane klucze (odporne na diakrytyki)
        home_key = normalize_player_key(row.home_name, row.tour)
        away_key = normalize_player_key(row.away_name, row.tour)

        # Pobieramy aktualny stan graczy (jeśli gracz pojawia się pierwszy raz, dostaje stan domyślny)
        home_state = players.setdefault(home_key, default_player_state())
        away_state = players.setdefault(away_key, default_player_state())

        # Odczytujemy dotychczasowy bilans H2H z perspektywy strony HOME
        h2h_key, home_is_first = make_h2h_key(home_key, away_key)
        h2h_rec = h2h_map.get(h2h_key, [0, 0])
        h2h_home_wins = h2h_rec[0] if home_is_first else h2h_rec[1]
        h2h_away_wins = h2h_rec[1] if home_is_first else h2h_rec[0]

        surface = str(row.surface) if pd.notna(row.surface) else "Unknown"

        # KROK A (PRZED MECZEM): Zapisujemy cechy wyliczone wyłącznie z przeszłości
        feats = compute_match_features(
            home_state=home_state,
            away_state=away_state,
            h2h_home_wins=h2h_home_wins,
            h2h_away_wins=h2h_away_wins,
            tour=row.tour,
            surface=surface,
            match_date=row.match_date,
        )

        # Dopisujemy kolumny pomocnicze (identyfikatory i zmienną celu — NIE wchodzą do macierzy X)
        feats["MATCH_ID"] = int(row.match_id)
        feats["MATCH_DATE"] = row.match_date
        feats["SEASON"] = int(row.season)
        feats["TOUR"] = str(row.tour)
        feats["MIN_MATCHES_PLAYED"] = min(
            home_state["matches_played"],
            away_state["matches_played"],
        )
        feats["TARGET_HOME_WIN"] = 1 if row.winner == "HOME" else 0
        feature_rows.append(feats)

        # KROK B (PO MECZU): Dopiero teraz uaktualniamy Elo, EWM, zmęczenie i H2H wynikiem tego meczu
        update_states_after_match(
            home_state=home_state,
            away_state=away_state,
            h2h_map=h2h_map,
            home_key=home_key,
            away_key=away_key,
            home_won=(row.winner == "HOME"),
            surface=surface,
            match_date=row.match_date,
            home_games=row.home_games,
            away_games=row.away_games,
            home_tb_won=row.home_tb_won,
            away_tb_won=row.away_tb_won,
        )

    features_df = pd.DataFrame(data=feature_rows)
    final_state = {"players": players, "h2h": h2h_map}
    return features_df, final_state









def save_local_artifacts(
    features_df: pd.DataFrame,
    final_state: dict,
) -> None:
    """Zapisuje gotowy zbiór treningowy CSV, listę kolumn oraz aktualny stan zawodników (JSON)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Zapis tabeli treningowej do pliku CSV
    features_df.to_csv(path_or_buf=TRAIN_CSV_PATH, index=False)

    # 2. Zapis dokładnej listy i kolejności kolumn cech dla train.py oraz send.py
    FEATURE_COLS_PATH.write_text(
        data=json.dumps(obj=FEATURE_COLS, indent=2),
        encoding="utf-8",
    )

    # 3. Konwersja obiektów Timestamp i deque na zwykłe teksty/listy, bo JSON ich nie obsługuje natywnie
    serializable_players = {}
    for key, p in final_state["players"].items():
        serializable_players[key] = {
            **p,
            "last_match_date": p["last_match_date"].isoformat()
            if p["last_match_date"] is not None
            else None,
            "recent_matches": [
                [ts.isoformat(), games] for ts, games in p["recent_matches"]
            ],
        }

    payload = {"players": serializable_players, "h2h": final_state["h2h"]}
    PLAYER_STATE_PATH.write_text(
        data=json.dumps(obj=payload, indent=2),
        encoding="utf-8",
    )


def load_player_state(path: Path = PLAYER_STATE_PATH) -> dict:
    raw = json.loads(s=path.read_text(encoding="utf-8"))
    players = {}
    for key, p in raw["players"].items():
        p["last_match_date"] = (
            pd.to_datetime(arg=p["last_match_date"], utc=True)
            if p["last_match_date"] is not None
            else None
        )
        p["recent_matches"] = deque(
            (pd.to_datetime(arg=ts, utc=True), float(games))
            for ts, games in p["recent_matches"]
        )
        players[key] = p
    return {"players": players, "h2h": raw["h2h"]}


def build_matchup_features(
    state: dict,
    home_name: str,
    away_name: str,
    tour: str,
    surface: str = "Unknown",
    match_date: str | pd.Timestamp | None = None,
) -> pd.Series:

    target_date = (
        pd.to_datetime(arg=match_date, utc=True)
        if match_date is not None
        else pd.Timestamp.now(tz="UTC")
    )

    home_key = normalize_player_key(home_name, tour)
    away_key = normalize_player_key(away_name, tour)

    home_state = state["players"].get(home_key, default_player_state())
    away_state = state["players"].get(away_key, default_player_state())

    h2h_key, home_is_first = make_h2h_key(home_key, away_key)
    h2h_rec = state["h2h"].get(h2h_key, [0, 0])
    h2h_home_wins = h2h_rec[0] if home_is_first else h2h_rec[1]
    h2h_away_wins = h2h_rec[1] if home_is_first else h2h_rec[0]

    feats = compute_match_features(
        home_state=home_state,
        away_state=away_state,
        h2h_home_wins=h2h_home_wins,
        h2h_away_wins=h2h_away_wins,
        tour=tour,
        surface=surface,
        match_date=target_date,
    )
    return pd.Series(data=feats)[FEATURE_COLS]











if __name__ == "__main__":
    # 1. Wczytujemy surowe mecze wyeksportowane wcześniej z PostgreSQL przez extract.py
    raw_df = pd.read_csv(filepath_or_buffer=RAW_CSV_PATH)

    # 2. Przeliczamy chronologicznie cechy i aktualny stan graczy
    features_df, final_state = prepare_training_dataset(raw_df=raw_df)

    # 3. Zapisujemy wszystkie artefakty na dysk
    save_local_artifacts(features_df=features_df, final_state=final_state)

    print(f"Wymiary tabeli treningowej: {features_df.shape}")
    print(f"Liczba cech wejściowych (FEATURE_COLS): {len(FEATURE_COLS)}")
    print(f"Liczba braków (NaN) w cechach: {int(features_df[FEATURE_COLS].isna().sum().sum())}")
    print(f"Zapisano stan dla {len(final_state['players'])} zawodników.")

    # 4. Szybki test zgodności kolumn między treningiem a predykcją na żywo (jak w basketball_engine)
    loaded_state = load_player_state(path=PLAYER_STATE_PATH)
    sample_feats = build_matchup_features(
        state=loaded_state,
        home_name="Jannik Sinner",
        away_name="Carlos Alcaraz",
        tour="ATP",
        surface="Hard",
        match_date="2026-12-02",
    )
    assert list(sample_feats.index) == FEATURE_COLS, "Niezgodność kolejności lub nazw kolumn!"

    # 5. Demonstracja konwersji gotowego wiersza na tablicę NumPy (1, 19) dla XGBoosta
    X_sample: np.ndarray = sample_feats.to_numpy(dtype=np.float32).reshape(1, -1)
    print(f"Test predykcji OK -> kształt wektora NumPy: {X_sample.shape}, typ: {X_sample.dtype}")