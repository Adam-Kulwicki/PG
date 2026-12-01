"""Pobieranie meczów NHL z publicznego API (api-web.nhle.com) do CSV.

API nie wymaga klucza. Oficjalnej dokumentacji brak, endpointy opisuje
społeczność: https://github.com/Zmalski/NHL-API-Reference

UWAGA: nazwy pól poniżej (homeTeam.abbrev, gameOutcome.lastPeriodType itd.)
są zgodne z opisem społeczności, ale NIE były jeszcze sprawdzone na żywym API.
Przed użyciem otwórz w przeglądarce np.:
    https://api-web.nhle.com/v1/club-schedule-season/WSH/20242025
i porównaj pola z funkcją _parse_game.

Użycie (zapis jednego sezonu do CSV):
    python -m hockey_engine.dataloader 20242025 --output data/nhl_20242025.csv
"""

import argparse
import csv
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen

from .replay import MATCH_COLUMNS


BASE_URL = "https://api-web.nhle.com/v1"
REGULAR_SEASON = 2
PLAYOFFS = 3
FINISHED_STATES = {"OFF", "FINAL"}
UPCOMING_STATES = {"FUT", "PRE"}


def _get_json(path: str) -> dict:
    request = Request(f"{BASE_URL}{path}", headers={"User-Agent": "pg-hockey-engine"})
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def team_abbrevs(season: str) -> list[str]:
    """Lista skrótów drużyn (np. WSH, BOS) z tabeli w połowie sezonu."""
    end_year = season[4:]
    data = _get_json(f"/standings/{end_year}-01-15")
    return sorted({row["teamAbbrev"]["default"] for row in data["standings"]})


def _parse_game(game: dict) -> dict[str, str]:
    """Zamienia mecz z API na wiersz w formacie silnika (kolumny MATCH_COLUMNS)."""
    return {
        "match_id": str(game["id"]),
        "starts_at": game["startTimeUTC"],
        "season": str(game["season"]),
        "home_team": game["homeTeam"]["abbrev"],
        "away_team": game["awayTeam"]["abbrev"],
        "home_goals": str(game["homeTeam"].get("score", "")),
        "away_goals": str(game["awayTeam"].get("score", "")),
        # REG / OT / SO
        "end_type": (game.get("gameOutcome") or {}).get("lastPeriodType", ""),
    }


def season_games(season: str, include_playoffs: bool = False, pause: float = 0.3) -> list[dict]:
    """Wszystkie mecze sezonu (surowe obiekty z API) bez duplikatów.

    Każdy mecz występuje w terminarzu obu drużyn, więc deduplikujemy po id.
    """
    game_types = {REGULAR_SEASON, PLAYOFFS} if include_playoffs else {REGULAR_SEASON}
    games: dict[int, dict] = {}
    for abbrev in team_abbrevs(season):
        data = _get_json(f"/club-schedule-season/{abbrev}/{season}")
        for game in data.get("games", []):
            if game.get("gameType") in game_types:
                games[game["id"]] = game
        time.sleep(pause)  # nie zasypujemy API zapytaniami
    return list(games.values())


def finished_matches(games: list[dict]) -> list[dict[str, str]]:
    return [_parse_game(g) for g in games if g.get("gameState") in FINISHED_STATES]


def upcoming_matches(games: list[dict]) -> list[dict[str, str]]:
    """Mecze, które się jeszcze nie odbyły (do liczenia prognoz na żywo)."""
    return [_parse_game(g) for g in games if g.get("gameState") in UPCOMING_STATES]


def upcoming_from_schedule(include_playoffs: bool = True) -> list[dict[str, str]]:
    """Nadchodzące mecze z terminarza na najbliższy tydzień (/schedule/now).

    Struktura odpowiedzi wg dokumentacji społeczności: gameWeek[].games[].
    Do sprawdzenia na żywym API.
    """
    game_types = {REGULAR_SEASON, PLAYOFFS} if include_playoffs else {REGULAR_SEASON}
    data = _get_json("/schedule/now")
    games = [
        game
        for day in data.get("gameWeek", [])
        for game in day.get("games", [])
        if game.get("gameType") in game_types
    ]
    return upcoming_matches(games)


def save_csv(rows: list[dict[str, str]], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=MATCH_COLUMNS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: (r["starts_at"], r["match_id"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pobierz mecze NHL do CSV")
    parser.add_argument("season", help="Sezon w formacie API, np. 20242025")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--playoffs", action="store_true", help="Dołącz mecze playoff")
    args = parser.parse_args()
    rows = finished_matches(season_games(args.season, args.playoffs))
    save_csv(rows, args.output)
    print(f"Zapisano {len(rows)} meczów do {args.output}")
