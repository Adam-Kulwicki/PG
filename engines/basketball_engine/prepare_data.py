import os
import pandas as pd
import numpy as np
import json
import requests
from pathlib import Path
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:3000")
GET_TIMEOUT = (10, 30)


def _create_get_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=5,
        connect=5,
        read=5,
        status=5,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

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


NBA_TEAM_TO_ABBR = {
    "Atlanta Hawks": "ATL",
    "Boston Celtics": "BOS",
    "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA",
    "Chicago Bulls": "CHI",
    "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL",
    "Denver Nuggets": "DEN",
    "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW",
    "Houston Rockets": "HOU",
    "Indiana Pacers": "IND",
    "Los Angeles Clippers": "LAC",
    "LA Clippers": "LAC",
    "Los Angeles Lakers": "LAL",
    "Memphis Grizzlies": "MEM",
    "Miami Heat": "MIA",
    "Milwaukee Bucks": "MIL",
    "Minnesota Timberwolves": "MIN",
    "New Orleans Pelicans": "NOP",
    "New York Knicks": "NYK",
    "Oklahoma City Thunder": "OKC",
    "Orlando Magic": "ORL",
    "Philadelphia 76ers": "PHI",
    "Phoenix Suns": "PHX",
    "Portland Trail Blazers": "POR",
    "Sacramento Kings": "SAC",
    "San Antonio Spurs": "SAS",
    "Toronto Raptors": "TOR",
    "Utah Jazz": "UTA",
    "Washington Wizards": "WAS",
}


# Zamieniamy pełne nazwy na skróty
def resolve_team_abbr(name: str) -> str:
    clean = name.strip()
    if clean.upper() in NBA_TEAM_TO_ABBR.values():
        return clean.upper()
    if clean in NBA_TEAM_TO_ABBR:
        return NBA_TEAM_TO_ABBR[clean]
    raise KeyError(f"Nieznana nazwa drużyny z serwera: '{name}'")


# Pobieramy zaawansowane statystyki z pola w jsonie
def extract_team_boxscore(
    details: dict, side: str, pts_for: float, pts_against: float
) -> dict[str, float]:
    side_lower = side.lower()  # "home" lub "away"
    side_upper = side.upper()  # "HOME" lub "AWAY"
    nested = (
        details.get(f"{side_lower}_stats")
        or details.get(f"{side_upper}_STATS")
        or details.get(side_lower)
        or details.get(side_upper)
        or {}
    )

    stats: dict[str, float] = {}
    for col in BASE_SIM_COLS:
        col_lower = col.lower()
        val = (
            nested.get(col)
            if col in nested
            else nested.get(col_lower)
            if col_lower in nested
            else details.get(f"{col}_{side_upper}")
            if f"{col}_{side_upper}" in details
            else details.get(f"{side_lower}_{col_lower}")
        )
        stats[col] = float(val) if val is not None else np.nan

    net_val = (
        nested.get("NET_RATING")
        or nested.get("net_rating")
        or details.get(f"NET_RATING_{side_upper}")
        or details.get(f"{side_lower}_net_rating")
    )
    if net_val is not None:
        stats["NET_RATING"] = float(net_val)
    elif not np.isnan(stats["OFF_RATING"]) and not np.isnan(stats["DEF_RATING"]):
        stats["NET_RATING"] = stats["OFF_RATING"] - stats["DEF_RATING"]
    else:
        stats["NET_RATING"] = float(pts_for - pts_against)

    return stats


# Funkcja odpowiedzialna za pobranie zakończonych meczów NBA z serwera i rozbicie ich na logi drużyn
def fetch_nba_info_from_server(
    finished_matches: list[dict] | None = None,
    date_from: str | None = None,
    backend_url: str = BACKEND_URL,
) -> pd.DataFrame:
    # Jeżeli nie przekazaliśmy gotowej listy meczów, pobieramy ją z endpointu /api/v1/matches
    if finished_matches is None:
        finished_matches = fetch_matches_from_server(
            status="FINISHED", date_from=date_from, backend_url=backend_url
        )
    # Jeżli nie mamy żadnych zakończonych meczy błąd pobrania info
    if not finished_matches:
        raise RuntimeError("Brak zakończonych meczów (FINISHED) na serwerze.")

    rows = []
    for m in finished_matches:
        if m.get("home_score") is None or m.get("away_score") is None:
            continue

        details = m.get("match_details") or {}
        home_abbr = resolve_team_abbr(m["home_name"])
        away_abbr = resolve_team_abbr(m["away_name"])

        # Wymiszenie parsowania z wiodącymi zerami dzięki temu mamy informacje, które gry to Playoffs
        is_po = bool(
            details.get("is_playoffs", False)
            or str(details.get("season_type", "")).lower() == "playoffs"
        )
        raw_gid = str(details.get("nba_game_id") or m["id"]).zfill(10)
        if is_po and not raw_gid.startswith(("004", "005")):
            raw_gid = "004" + raw_gid[3:]

        home_pts = float(m["home_score"])
        away_pts = float(m["away_score"])
        # Pobranie zaawansowanych statystyk (ORtg, DRtg, Pace, eFG%, TS%, PIE) dla obu drużyn
        home_stats = extract_team_boxscore(details, "HOME", home_pts, away_pts)
        away_stats = extract_team_boxscore(details, "AWAY", away_pts, home_pts)

        base_meta = {
            "GAME_ID": raw_gid,
            "SERVER_MATCH_ID": m["id"],
            "GAME_DATE": m["match_date"],
            "SEASON_YEAR": m["season"],
        }
        # Rozbijamy każdy mecz na wiersz gości i wiersz gospodarzy
        rows.append(
            {
                **base_meta,
                "TEAM_ID": m["home_participant_id"],
                "TEAM_ABBREVIATION": home_abbr,
                "MATCHUP": f"{home_abbr} vs. {away_abbr}",
                "PTS": home_pts,
                **home_stats,
            }
        )
        rows.append(
            {
                **base_meta,
                "TEAM_ID": m["away_participant_id"],
                "TEAM_ABBREVIATION": away_abbr,
                "MATCHUP": f"{away_abbr} @ {home_abbr}",
                "PTS": away_pts,
                **away_stats,
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError("Nie udało się zbudować tabeli meczów z danych serwera.")
    return df


def fetch_matches_from_server(
    status: str | None = None,
    season: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    backend_url: str = BACKEND_URL,
) -> list[dict]:
    all_matches = []
    offset = 0
    limit = 1000

    with _create_get_session() as session:
        while True:
            params: dict[str, str | int] = {
                "sport": "BASKETBALL",
                "competition": "NBA",
                "limit": limit,
                "offset": offset,
            }
            if status:
                params["status"] = status
            if season:
                params["season"] = season
            if date_from:
                params["date_from"] = date_from
            if date_to:
                params["date_to"] = date_to

            resp = session.get(
                f"{backend_url.rstrip('/')}/api/v1/matches",
                params=params,
                timeout=GET_TIMEOUT,
            )
            resp.raise_for_status()
            batch = resp.json()

            if not batch:
                break

            all_matches.extend(batch)
            offset += len(batch)

    return all_matches


def fetch_player_ratings_from_server(
    season: str | None = None,
    backend_url: str = BACKEND_URL,
) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    params = {}
    if season:
        params["season"] = season

    with _create_get_session() as session:
        resp = session.get(
            f"{backend_url.rstrip('/')}/api/v1/basketball/players",
            params=params,
            timeout=GET_TIMEOUT,
        )
        resp.raise_for_status()
        rows = resp.json()

    if not rows:
        return pd.DataFrame(), {}

    df = pd.DataFrame(rows).rename(
        columns={
            "nba_player_id": "PLAYER_ID",
            "player_name": "PLAYER_NAME",
            "team_short_code": "TEAM_ABBREVIATION",
            "gp": "GP",
            "min": "MIN",
            "off_rating": "OFF_RATING",
            "def_rating": "DEF_RATING",
            "net_rating": "NET_RATING",
            "pie": "PIE",
            "usg_pct": "USG_PCT",
        }
    )

    numeric_cols = [
        "GP",
        "MIN",
        "OFF_RATING",
        "DEF_RATING",
        "NET_RATING",
        "PIE",
        "USG_PCT",
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    small_sample = (df["MIN"] < 10.0) | (df["GP"] < 3)
    df.loc[small_sample, "PIE"] = df.loc[small_sample, "PIE"].clip(upper=0.10)

    df["MIN_SHARE"] = (df["MIN"] / 240.0).clip(upper=0.20)
    df["PLAYER_RATING"] = (df["PIE"] * 100 * 0.6 + (df["NET_RATING"] + 15) * 0.4) * (
        df["MIN"] / 36.0
    )

    out_statuses = {"OUT", "SUSPENSION", "DOUBTFUL"}
    missing_by_team: dict[str, list[str]] = {}
    if "injury_status" in df.columns:
        injured = df[df["injury_status"].isin(out_statuses)]
        for team_code, group in injured.groupby("TEAM_ABBREVIATION"):
            missing_by_team[str(team_code).upper()] = group["PLAYER_NAME"].tolist()

    return df, missing_by_team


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


def sync_elo_from_server(
    elo_path: str = "models/current_elo.json",
    finished_matches: list[dict] | None = None,
    backend_url: str = BACKEND_URL,
) -> dict[str, float]:
    path = Path(elo_path)
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
    else:
        state = {
            "last_season": None,
            "last_synced_date": None,
            "processed_server_match_ids": [],
            "ratings": {},
        }

    ratings: dict[str, float] = state.get("ratings", {})
    last_season = state.get("last_season")
    last_synced_date = state.get("last_synced_date")
    processed_server_ids = set(state.get("processed_server_match_ids", []))

    cutoff_date = None
    if last_synced_date:
        cutoff_date = (
            pd.to_datetime(last_synced_date, utc=True) - pd.Timedelta(hours=48)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

    if finished_matches is None:
        finished_matches = fetch_matches_from_server(
            status="FINISHED",
            date_from=cutoff_date,
            backend_url=backend_url,
        )

    finished_sorted = sorted(finished_matches, key=lambda m: (m["match_date"], m["id"]))

    updated = False
    for m in finished_sorted:
        if m.get("home_score") is None or m.get("away_score") is None:
            continue
        if m["id"] in processed_server_ids:
            continue
        if cutoff_date and m["match_date"] <= cutoff_date:
            processed_server_ids.add(m["id"])
            updated = True
            continue

        if last_season and m["season"] != last_season:
            for team, rating in ratings.items():
                ratings[team] = 0.75 * rating + 375.0
        last_season = m["season"]

        ratings = update_elo_single_game(
            elo=ratings,
            home_team=resolve_team_abbr(m["home_name"]),
            away_team=resolve_team_abbr(m["away_name"]),
            home_won=(m["home_score"] > m["away_score"]),
        )
        processed_server_ids.add(m["id"])
        last_synced_date = m["match_date"]
        updated = True

    if updated:
        path.parent.mkdir(parents=True, exist_ok=True)
        state["ratings"] = ratings
        state["last_season"] = last_season
        state["last_synced_date"] = last_synced_date
        state["processed_server_match_ids"] = sorted(processed_server_ids)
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
    df["GAME_DATE"] = pd.to_datetime(df["GAME_DATE"]).dt.tz_localize(None)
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
        pd.to_datetime(match_date).tz_localize(None)
        if match_date
        else pd.Timestamp.today().normalize()
    )
    teams = {home_team.upper(), away_team.upper()}

    # Filtrujemy od razu 2 drużyny zamiast kopiować i parsować całą tabelę
    sub_df = df[df["TEAM_ABBREVIATION"].isin(teams)].copy()
    sub_df["GAME_DATE"] = pd.to_datetime(sub_df["GAME_DATE"]).dt.tz_localize(None)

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


def load_server_data(
    player_season: str | None = None,
    elo_path: str = "models/current_elo.json",
    lookback_days: int = 760,
    forecast_days: int = 7,
    backend_url: str = BACKEND_URL,
) -> dict:
    # Pobiera z serwera tylko świeże dane potrzebne do predykcji:
    # - mecze z ostatnich `lookback_days` dni (do aktualizacji lokalnego Elo i EWM5/EWM15),
    # - statystyki i kontuzje graczy,
    # - nadchodzące mecze SCHEDULED.

    # Wyliczenie daty dla odpowiedniego formatu dla Rusta
    date_from = (pd.Timestamp.now("UTC") - pd.Timedelta(days=lookback_days)).isoformat()
    date_to = (pd.Timestamp.now("UTC") + pd.Timedelta(days=forecast_days)).isoformat()
    recent_finished = fetch_matches_from_server(
        status="FINISHED",
        date_from=date_from,
        backend_url=backend_url,
    )
    current_elo = sync_elo_from_server(
        elo_path=elo_path,
        finished_matches=recent_finished,
        backend_url=backend_url,
    )
    raw_games_df = fetch_nba_info_from_server(finished_matches=recent_finished)
    players_df, missing_by_team = fetch_player_ratings_from_server(
        season=player_season, backend_url=backend_url
    )
    scheduled_matches = fetch_matches_from_server(
        status="SCHEDULED",
        date_from=pd.Timestamp.now("UTC").isoformat(),
        date_to=date_to,
        backend_url=backend_url,
    )

    return {
        "raw_games": raw_games_df,
        "players": players_df,
        "missing_by_team": missing_by_team,
        "current_elo": current_elo,
        "scheduled_matches": scheduled_matches,
    }


if __name__ == "__main__":
    data = load_server_data()
    if data["scheduled_matches"]:
        first_match = data["scheduled_matches"][0]
        h_abbr = resolve_team_abbr(first_match["home_name"])
        a_abbr = resolve_team_abbr(first_match["away_name"])
        feats, _ = build_matchup_features(
            df=data["raw_games"],
            current_elo=data["current_elo"],
            home_team=h_abbr,
            away_team=a_abbr,
            players_df=data["players"],
            missing_home=data["missing_by_team"].get(h_abbr, []),
            missing_away=data["missing_by_team"].get(a_abbr, []),
            match_date=first_match["match_date"],
        )
