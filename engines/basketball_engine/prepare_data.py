import time
import pandas as pd
import numpy as np
from nba_api.stats.endpoints import teamgamelogs, leaguedashplayerstats
import json
from pathlib import Path

BASE_SIM_COLS = [
    "OFF_RATING",
    "DEF_RATING",
    "PACE",
    "EFG_PCT",
    "TS_PCT",
    "TM_TOV_PCT",
    "OREB_PCT",
    "PIE",
]
STATS_COLS = BASE_SIM_COLS + ["NET_RATING"]
adv_cols = ["GAME_ID", "TEAM_ID"] + STATS_COLS


# Funkcja odpowiedzialna za pobranie wszystkich meczów z NBA z lat 2018 do 2026
def fetch_nba_info(
    start_year: int = 2018,
    end_year: int = 2026,
    season_types: tuple = ("Regular Season", "Playoffs"),
) -> pd.DataFrame:
    all_info = []

    for year in range(start_year, end_year + 1):
        season_str = f"{year}-{str(year + 1)[-2:]}"  # to aktualny sezon który pobieramy
        # Pobieramy statystyki zarówno z playoffów jak i sezonu regularnego
        for s_type in season_types:
            try:
                # Pobranie statystyk podstawowych tj. PTS, FGA, FTA, OREB, TOV, WL, MATCHUP
                base_df = teamgamelogs.TeamGameLogs(
                    season_nullable=season_str,
                    season_type_nullable=s_type,
                    measure_type_player_game_logs_nullable="Base",
                    timeout=60,
                ).get_data_frames()[0]
                time.sleep(0.7)  # Krótka pauza dla bezpieczeństwa IP

                # Pobranie bardziej zaawansowanych statystyk (dokładne ORtg, DRtg, Pace, eFG%, TS%, PIE)
                adv_df = teamgamelogs.TeamGameLogs(
                    season_nullable=season_str,
                    season_type_nullable=s_type,
                    measure_type_player_game_logs_nullable="Advanced",
                    timeout=60,
                ).get_data_frames()[0]
                time.sleep(0.7)  # Znowu czekamy chwilę dla bezpieczeństwa IP

                if base_df.empty or adv_df.empty:
                    continue

                # Wymuszenie prawdiłowego parsonwania game_id
                base_df["GAME_ID"] = base_df["GAME_ID"].astype(str)
                adv_df["GAME_ID"] = adv_df["GAME_ID"].astype(str)
                # Łączymy wszystkie cechy do jednej tabeli wybierając tylko
                # pożądane (z adv_cols)
                merged = pd.merge(
                    base_df, adv_df[adv_cols], on=["GAME_ID", "TEAM_ID"], how="inner"
                )
                all_info.append(merged)

            except Exception as e:
                print(f"Błąd podczas pobierania {season_str} ({s_type}): {e}")
                time.sleep(3)  # W razie przycięcia serwerów odczekujemy chwilę

    # Jeżeli nasze informacje sa puste gdzieś popełniliśmy błąd
    if not all_info:
        raise RuntimeError("Nie udało się pobrać żadnych danych")

    return pd.concat(all_info, ignore_index=True)


def fetch_player_ratings(season: str = "2026-27") -> pd.DataFrame:
    # Pobieranie statystyk aktywnych graczy w sezonie i liczy ich rating (wpływ na grę)
    df = leaguedashplayerstats.LeagueDashPlayerStats(
        season=season,
        measure_type_detailed_defense="Advanced",
        per_mode_detailed="PerGame",
        timeout=60,
    ).get_data_frames()[0]
    time.sleep(0.7)

    cols = [
        "PLAYER_ID",
        "PLAYER_NAME",
        "TEAM_ABBREVIATION",
        "GP",
        "MIN",
        "OFF_RATING",
        "DEF_RATING",
        "NET_RATING",
        "PIE",
        "USG_PCT",
    ]
    df = df[cols].copy()

    # Pomijamy osoby, które rozegrały osoby "3 świetne minuty" aby nie zanieczyścić danych
    # Aby osoba liczyła się do danych musi mięc rozegrane 3 gry i co najmniej 10 minut
    small_sample = (df["MIN"] < 10.0) | (df["GP"] < 3)
    df.loc[small_sample, "PIE"] = df.loc[small_sample, "PIE"].clip(upper=0.10)

    df["MIN_SHARE"] = (df["MIN"] / 240.0).clip(upper=0.20)
    df["PLAYER_RATING"] = (df["PIE"] * 100 * 0.6 + (df["NET_RATING"] + 15) * 0.4) * (
        df["MIN"] / 36.0
    )
    return df


def calculate_missing_penalty(
    players_df: pd.DataFrame | None,
    team_abbr: str,
    missing_players: list[str] | None,
) -> tuple[float, float]:
    if players_df is None or players_df.empty or not missing_players:
        return 0.0, 0.0

    rot_players = players_df[(players_df["GP"] >= 5) & (players_df["MIN"] >= 12.0)]
    if rot_players.empty:
        league_off, league_def = 114.0, 114.0
    else:
        league_off = float(rot_players["OFF_RATING"].median())
        league_def = float(rot_players["DEF_RATING"].median())

    team_roster = players_df[players_df["TEAM_ABBREVIATION"] == team_abbr.upper()]
    out_df = team_roster[team_roster["PLAYER_NAME"].isin(missing_players)].copy()
    if out_df.empty:
        return 0.0, 0.0

    valid_mask = (out_df["GP"] >= 3) & (out_df["MIN"] >= 10.0)
    out_df = out_df[valid_mask]
    if out_df.empty:
        return 0.0, 0.0

    off_diff = (out_df["OFF_RATING"] - league_off).clip(lower=0.0, upper=15.0)
    def_diff = (league_def - out_df["DEF_RATING"]).clip(lower=0.0, upper=15.0)

    raw_off_loss = (off_diff * (out_df["MIN"] / 48.0) * 0.65).sum()
    raw_def_loss = (def_diff * (out_df["MIN"] / 48.0) * 0.65).sum()

    off_loss = (
        raw_off_loss if raw_off_loss <= 5.0 else 5.0 + np.sqrt(raw_off_loss - 5.0) * 1.5
    )
    def_loss = (
        raw_def_loss if raw_def_loss <= 5.0 else 5.0 + np.sqrt(raw_def_loss - 5.0) * 1.5
    )

    return -float(off_loss), float(def_loss)


def add_elo_ratings(
    games: pd.DataFrame,
    k_factor: float = 20.0,  # Ile dostanie punktów dostanie zwycięska drużyna
    home_adv: float = 70.0,  # Ile "dodatwkoych" punktów daje fakt bycia gospodarzem
) -> tuple[pd.DataFrame, dict]:

    games = games.sort_values("GAME_DATE").reset_index(drop=True)
    elo: dict[str, float] = {}
    last_season = None
    elo_home, elo_away = [], []

    # Przeliczamy po wszystkich meczach aby zrobić rzetelny ranking elo
    for row in games.itertuples():
        # Robimy soft reset dla nowego sezonu z uwagi na zmianę składów i układów
        # oraz ogólny zastój w graniu
        if last_season and row.SEASON_YEAR != last_season:
            for team, rating in elo.items():
                elo[team] = 0.75 * rating + 375.0
        last_season = row.SEASON_YEAR

        h_team = row.TEAM_ABBREVIATION_HOME
        a_team = row.TEAM_ABBREVIATION_AWAY

        # pobieramy rankingi meczowe przed meczem, jeżeli nie mają bierzemy 1500
        h_val = elo.get(h_team, 1500.0)
        a_val = elo.get(a_team, 1500.0)

        elo_home.append(h_val)
        elo_away.append(a_val)

        # Obliczamy szansę drużyny na wygranie i na tej podstawie wyliczamy
        # możliwe punkty elo do przyznania
        prob_home = 1.0 / (1.0 + 10.0 ** ((a_val - (h_val + home_adv)) / 400.0))
        shift = k_factor * (row.TARGET_HOME_WIN - prob_home)

        # Aktualizujemy punkty elo drużyny
        elo[h_team] = h_val + shift
        elo[a_team] = a_val - shift

    # Aktualizujemy punkty elo
    games["ELO_HOME"] = elo_home
    games["ELO_AWAY"] = elo_away
    games["DIFF_ELO"] = games["ELO_HOME"] - games["ELO_AWAY"]
    # Zwracamy tabelę do treningu
    return games, elo


def update_elo_single_game(
    elo: dict[str, float],
    home_team: str,
    away_team: str,
    home_won: bool,
    k_factor: float = 20.0,
    home_adv: float = 70.0,
) -> dict[str, float]:
    # Robimy to samo co w funkcji wyżej tylko w momencie aktualizacji wyników nie Przeliczamy
    # całej historii od nowa tylko robimy aktualizację elo o roozegrany mecz
    h_team = home_team.upper()
    a_team = away_team.upper()

    h_val = elo.get(h_team, 1500.0)
    a_val = elo.get(a_team, 1500.0)

    prob_home = 1.0 / (1.0 + 10.0 ** ((a_val - (h_val + home_adv)) / 400.0))
    shift = k_factor * (float(home_won) - prob_home)

    elo[h_team] = h_val + shift
    elo[a_team] = a_val - shift
    return elo


def sync_elo(
    finished_games: pd.DataFrame,
    elo_path: str = "models/current_elo.json",
) -> dict[str, float]:
    # Wczytujemy plik z obecnymi elo i uzupełniamy go o zakończone mecze
    path = Path(elo_path)
    state = json.loads(path.read_text(encoding="utf-8"))

    ratings: dict[str, float] = state["ratings"]

    # Z uwagi na to jak zapisane są mecze w NBA (str z wiodącymi zerami) musimy się uchronić przed ich stratą
    processed_ids = {str(gid).zfill(10) for gid in state.get("processed_game_ids", [])}
    last_season = state.get("last_season")

    finished_games = finished_games.copy()
    finished_games["GAME_ID"] = finished_games["GAME_ID"].astype(str).str.zfill(10)

    new_games = finished_games[
        ~finished_games["GAME_ID"].isin(processed_ids)
    ].sort_values("GAME_DATE")

    if new_games.empty:
        return ratings

    for row in new_games.itertuples():
        if last_season and row.SEASON_YEAR != last_season:
            for team, rating in ratings.items():
                ratings[team] = 0.75 * rating + 375.0
        last_season = row.SEASON_YEAR

        ratings = update_elo_single_game(
            elo=ratings,
            home_team=row.TEAM_ABBREVIATION_HOME,
            away_team=row.TEAM_ABBREVIATION_AWAY,
            home_won=bool(row.PTS_HOME > row.PTS_AWAY),
        )
        processed_ids.add(row.GAME_ID)

    state["ratings"] = ratings
    state["last_season"] = last_season
    state["processed_game_ids"] = list(processed_ids)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    return ratings


def prepare_training_data(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str], dict]:
    # Tworzymy gotowy zbiór treningowy do wytrenowania modelu z kopi DataFrame
    df = df.copy()

    # Konwertujemy GAME_DATE na datę i sotujemy do średnich kroczących
    # Stwierdzamy:
    # - czy drużyna grała u siebie czy na wyjeździe
    # - ile miała dni odpoczynku (max 7 dni bo potem nie ma sensu trzymać większej ilości dni)
    # - czy gra dzień po dniu
    # Nadal chroniąć się przed utratą informacji z game_id
    df["GAME_ID"] = df["GAME_ID"].astype(str).str.zfill(10)
    df["GAME_DATE"] = pd.to_datetime(df["GAME_DATE"])
    df = df.sort_values(["TEAM_ID", "GAME_DATE"]).reset_index(drop=True)

    df["IS_HOME"] = df["MATCHUP"].str.contains("vs.").astype(int)
    df["IS_PLAYOFFS"] = df["GAME_ID"].str.startswith(("004", "005")).astype(int)

    df["DAYS_REST"] = (
        df.groupby("TEAM_ID")["GAME_DATE"].diff().dt.days.fillna(7).clip(upper=7)
    )
    df["IS_B2B"] = (df["DAYS_REST"] == 1).astype(int)

    # Tworzymy średnie kroczące z 5 i 15 meczów mówiące o dyspozycji danego zespołu
    for col in STATS_COLS:
        shifted = df.groupby("TEAM_ID")[col].shift(1)
        df[f"{col}_EWM5"] = (
            shifted.groupby(df["TEAM_ID"])
            .ewm(span=5, min_periods=3)
            .mean()
            .reset_index(level=0, drop=True)
        )
        df[f"{col}_EWM15"] = (
            shifted.groupby(df["TEAM_ID"])
            .ewm(span=15, min_periods=5)
            .mean()
            .reset_index(level=0, drop=True)
        )

    feature_base = [c for c in df.columns if "_EWM" in c] + ["DAYS_REST", "IS_B2B"]
    keep_cols = [
        "GAME_ID",
        "GAME_DATE",
        "SEASON_YEAR",
        "TEAM_ABBREVIATION",
        "PTS",
    ] + feature_base

    # Rodzielamy tabelę na statystyki gości i gospodarzy a następnie łączymy po id
    # dzięki temu jeden wiersz to całe info o meczu
    home_df = df[df["IS_HOME"] == 1][keep_cols + ["IS_PLAYOFFS"]]
    away_df = df[df["IS_HOME"] == 0][keep_cols]

    games = pd.merge(
        home_df,
        away_df,
        on=["GAME_ID", "GAME_DATE", "SEASON_YEAR"],
        suffixes=("_HOME", "_AWAY"),
        how="inner",
    )

    # Ponieważ drzewa XGBoost działają programi kolumn uzywamy różnic do celniejszego oceniania
    # przewagi
    games["DIFF_NET_RTG_15"] = (
        games["NET_RATING_EWM15_HOME"] - games["NET_RATING_EWM15_AWAY"]
    )
    games["DIFF_NET_RTG_5"] = (
        games["NET_RATING_EWM5_HOME"] - games["NET_RATING_EWM5_AWAY"]
    )
    games["DIFF_REST"] = games["DAYS_REST_HOME"] - games["DAYS_REST_AWAY"]
    games["EXPECTED_PACE"] = (games["PACE_EWM15_HOME"] + games["PACE_EWM15_AWAY"]) / 2

    # Ustalnenie któ©a drużyna wygrała
    games["TARGET_HOME_WIN"] = (games["PTS_HOME"] > games["PTS_AWAY"]).astype(int)

    # Liczymy ranking elo dla drużyn
    games, current_elo = add_elo_ratings(games)

    # Usuwamy mecze które mają wartość NaN
    games = games.dropna().sort_values("GAME_DATE").reset_index(drop=True)

    # Filtrujemy identyfikatory, nazwy żeby nie był← cechą predykcyjną
    exclude = {
        "GAME_ID",
        "GAME_DATE",
        "SEASON_YEAR",
        "TEAM_ABBREVIATION_HOME",
        "TEAM_ABBREVIATION_AWAY",
        "PTS_HOME",
        "PTS_AWAY",
        "TARGET_HOME_WIN",
    }
    feature_cols = [c for c in games.columns if c not in exclude]

    # Zwracamy gotową tabelę listę kolumn wejściowych i aktualne punkty elo
    return games, feature_cols, current_elo


def build_matchup_features(
    df: pd.DataFrame,
    current_elo: dict,
    home_team: str,
    away_team: str,
    players_df: pd.DataFrame | None = None,
    missing_home: list[str] | None = None,
    missing_away: list[str] | None = None,
    match_date: str | pd.Timestamp | None = None,
) -> tuple[pd.Series, dict[str, np.ndarray]]:
    # Zmeiniamy na typ danych na datę i normalizujemy
    target_date = (
        pd.to_datetime(match_date) if match_date else pd.Timestamp.today().normalize()
    )
    teams = {home_team.upper(), away_team.upper()}

    # Filtrujemy od razu 2 drużyny zamiast kopiować i parsować całą tabelę
    sub_df = df[df["TEAM_ABBREVIATION"].isin(teams)].copy()
    sub_df["GAME_DATE"] = pd.to_datetime(sub_df["GAME_DATE"])

    # Bierzemy mecze przed datą meczu aby uniknąć wycieku danych
    sub_df = sub_df[sub_df["GAME_DATE"] < target_date].sort_values("GAME_DATE")

    # Wykrywanie Playoffs/PlayIn po id
    is_po = int(
        (target_date.month == 4 and target_date.day >= 12)
        or target_date.month in (5, 6)
    )
    global_cov = np.nan_to_num(df[BASE_SIM_COLS].tail(300).cov().values, nan=0.0)

    features: dict[str, float | int] = {"IS_PLAYOFFS": is_po}
    cov_matrices: dict[str, np.ndarray] = {}

    # Wyliczamy cechy dla gości i gospodarzy
    for team, suffix, missing in [
        (home_team.upper(), "HOME", missing_home),
        (away_team.upper(), "AWAY", missing_away),
    ]:
        team_df = sub_df[sub_df["TEAM_ABBREVIATION"] == team]
        # Żeby mieć średnie korczące z 5 i 15 meczy to tyle meczy musi się odbyć
        if len(team_df) < 5:
            raise ValueError(f"Za mało danych historycznych dla drużyny: {team}")
        # Liczymy dni przerwy do meczu
        days_rest = int(
            np.clip((target_date - team_df["GAME_DATE"].iloc[-1]).days, 1, 7)
        )
        features[f"DAYS_REST_{suffix}"] = days_rest
        # Sprawdzamy czy mecz jest back to back
        features[f"IS_B2B_{suffix}"] = int(days_rest == 1)
        # Wyciągamy elo drużyny
        features[f"ELO_{suffix}"] = current_elo.get(team, 1500.0)

        # Liczymy kary ofensywne i defensywne na podstawie brakujących zawodników
        off_pen, def_pen = calculate_missing_penalty(players_df, team, missing)

        # Liczymy EWM naraz dla wszystkich kolumn z BASE_SIM_COLS
        for span, min_p in ((5, 3), (15, 5)):
            ewm = (
                team_df[BASE_SIM_COLS].ewm(span=span, min_periods=min_p).mean().iloc[-1]
            )
            ewm["OFF_RATING"] += off_pen
            ewm["DEF_RATING"] += def_pen
            ewm["NET_RATING"] = ewm["OFF_RATING"] - ewm["DEF_RATING"]
            features.update(
                {f"{col}_EWM{span}_{suffix}": float(val) for col, val in ewm.items()}
            )
        # Uzupełniamy macierze kowariancji potrzebne do metody Monte Carlo (TO-DO)
        # Mnożenie 1e-6 jest po to aby macierz była określona
        team_cov = np.nan_to_num(team_df[BASE_SIM_COLS].tail(15).cov().values, nan=0.0)
        shrunk_cov = 0.7 * team_cov + 0.3 * global_cov
        cov_matrices[suffix] = shrunk_cov + np.eye(len(BASE_SIM_COLS)) * 1e-6

    # Updatejumy nasze features
    features.update(
        {
            "DIFF_ELO": features["ELO_HOME"] - features["ELO_AWAY"],
            "DIFF_NET_RTG_15": features["NET_RATING_EWM15_HOME"]
            - features["NET_RATING_EWM15_AWAY"],
            "DIFF_NET_RTG_5": features["NET_RATING_EWM5_HOME"]
            - features["NET_RATING_EWM5_AWAY"],
            "DIFF_REST": features["DAYS_REST_HOME"] - features["DAYS_REST_AWAY"],
            "EXPECTED_PACE": (features["PACE_EWM15_HOME"] + features["PACE_EWM15_AWAY"])
            / 2,
        }
    )
    # Zwracamy cechy do predykcji
    return pd.Series(features), cov_matrices


# Zapis danych lokalnych
def save_local_data(
    raw_games_df: pd.DataFrame,
    players_df: pd.DataFrame,
    games_train_df: pd.DataFrame,
    feature_cols: list[str],
    current_elo: dict[str, float],
    data_dir: str = "data",
) -> None:
    out_dir = Path(data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_games_df.to_parquet(out_dir / "raw_team_logs.parquet", index=False)
    players_df.to_parquet(out_dir / "player_ratings.parquet", index=False)
    games_train_df.to_parquet(out_dir / "games_train.parquet", index=False)

    (out_dir / "feature_cols.json").write_text(
        json.dumps(feature_cols, indent=2), encoding="utf-8"
    )
    elo_state = {
        "last_season": str(games_train_df["SEASON_YEAR"].iloc[-1]),
        "processed_game_ids": sorted(
            games_train_df["GAME_ID"].astype(str).str.zfill(10).tolist()
        ),
        "ratings": current_elo,
    }
    (out_dir / "current_elo.json").write_text(
        json.dumps(elo_state, indent=2), encoding="utf-8"
    )
    print("Zapisano lokalne pliki")


# Odczyt danych lokalnych
def load_local_data(data_dir: str = "data") -> dict:
    in_dir = Path(data_dir)
    raw_games_df = pd.read_parquet(in_dir / "raw_team_logs.parquet")
    raw_games_df["GAME_ID"] = raw_games_df["GAME_ID"].astype(str).str.zfill(10)

    players_df = pd.read_parquet(in_dir / "player_ratings.parquet")
    games_train_df = pd.read_parquet(in_dir / "games_train.parquet")
    feature_cols = json.loads(
        (in_dir / "feature_cols.json").read_text(encoding="utf-8")
    )
    elo_state = json.loads((in_dir / "current_elo.json").read_text(encoding="utf-8"))

    return {
        "raw_games": raw_games_df,
        "players": players_df,
        "games_train": games_train_df,
        "feature_cols": feature_cols,
        "elo_state": elo_state,
    }


if __name__ == "__main__":
    data_path = Path("data/raw_team_logs.parquet")

    if not data_path.exists():
        df_raw = fetch_nba_info(start_year=2018, end_year=2026)
        df_players = fetch_player_ratings(season="2026-27")
        games_df, feature_cols, current_elo = prepare_training_data(df_raw)
        save_local_data(df_raw, df_players, games_df, feature_cols, current_elo)
    else:
        local = load_local_data()
        df_raw = local["raw_games"]
        df_players = local["players"]
        games_df = local["games_train"]
        feature_cols = local["feature_cols"]
        current_elo = local["elo_state"]["ratings"]

    print("Wymiary tabeli treningowej:", games_df.shape)
    print("Liczba cech wejściowych (feature_cols):", len(feature_cols))
    print("Liczba braków (NaN) w zbiorze:", int(games_df.isna().sum().sum()))

    # Test zgodności kolumn między treningiem a predykcją:
    feats, covs = build_matchup_features(
        df=df_raw,
        current_elo=current_elo,
        home_team="NYK",
        away_team="SAS",
        players_df=df_players,
        match_date="2026-12-02",
    )
    assert set(feats.index) == set(feature_cols), "Niezgodność kolumn!"
