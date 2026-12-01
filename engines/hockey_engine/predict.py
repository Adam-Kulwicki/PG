"""Prognozy dla nadchodzących meczów NHL w formacie POST /api/v1/predictions.

1. Buduje ratingi Elo z historii zakończonych meczów (CSV).
2. Liczy prawdopodobieństwa dla nadchodzących meczów.
3. Zapisuje gotowe payloady do pliku JSON i/lub wysyła je na serwer.

Nadchodzące mecze można podać jako CSV (kolumny: match_id, starts_at, season,
home_team, away_team) albo pobrać z API NHL opcją --fetch-upcoming.

match_id:
  Backend wymaga ID meczu z własnej bazy. Dopóki hokeja nie ma w backendzie,
  w pliku zapisywane jest ID meczu z NHL. Gdy hokej będzie w bazie, podaj
  --id-map (CSV z kolumnami nhl_id, backend_id) i --send.

Przykłady (z katalogu engines/):
    python -m hockey_engine.predict hockey_engine/sample_history.csv \
        --upcoming-csv hockey_engine/sample_upcoming.csv --output predictions.json

    python -m hockey_engine.predict data/nhl_20242025.csv --fetch-upcoming \
        --output predictions.json

    python -m hockey_engine.predict data/nhl_20242025.csv --fetch-upcoming \
        --id-map data/id_map.csv --send http://localhost:8080
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .elo import (
    INITIAL_RATING,
    regress_to_mean,
    three_way_probabilities,
    two_way_probabilities,
)
from .predictions_client import build_payload, send_prediction
from .replay import MARKETS, Match, read_matches, replay_matches


UPCOMING_COLUMNS = ("match_id", "starts_at", "season", "home_team", "away_team")


def read_upcoming(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = set(UPCOMING_COLUMNS).difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Brak kolumn w {path} ({', '.join(sorted(missing))})")
        return [{c: (row[c] or "").strip() for c in UPCOMING_COLUMNS} for row in reader]


def read_id_map(path: Path) -> dict[str, int]:
    """CSV z kolumnami nhl_id, backend_id."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return {row["nhl_id"].strip(): int(row["backend_id"]) for row in csv.DictReader(stream)}


def current_state(history: list[Match]) -> tuple[dict[str, float], dict[str, str]]:
    """Ratingi po całej historii oraz ostatni sezon, w którym grała każda drużyna."""
    _, ratings = replay_matches(history)
    last_season: dict[str, str] = {}
    for match in history:  # mecze są posortowane chronologicznie
        last_season[match.home_team] = match.season
        last_season[match.away_team] = match.season
    return ratings, last_season


def team_rating(team: str, season: str, ratings: dict[str, float], last_season: dict[str, str]) -> float:
    """Rating drużyny na mecz w danym sezonie (z powrotem do średniej po zmianie sezonu)."""
    rating = ratings.get(team, INITIAL_RATING)
    if team in last_season and last_season[team] != season:
        rating = regress_to_mean(rating)
    return rating


def build_predictions(
    history: list[Match],
    upcoming: list[dict[str, str]],
    market: str = "12",
    id_map: dict[str, int] | None = None,
) -> list[dict]:
    """Zwraca listę payloadów gotowych do wysłania na POST /api/v1/predictions."""
    if market not in MARKETS:
        raise ValueError(f"Rynek musi być jednym z {MARKETS}")
    probabilities = three_way_probabilities if market == "1x2" else two_way_probabilities
    ratings, last_season = current_state(history)

    payloads = []
    for game in upcoming:
        home_rating = team_rating(game["home_team"], game["season"], ratings, last_season)
        away_rating = team_rating(game["away_team"], game["season"], ratings, last_season)
        prob_home, prob_draw, prob_away = probabilities(home_rating, away_rating)

        nhl_id = game["match_id"]
        if id_map is not None:
            if nhl_id not in id_map:
                continue  # meczu nie ma jeszcze w bazie backendu
            match_id = id_map[nhl_id]
        else:
            match_id = int(nhl_id)

        payloads.append(build_payload(
            match_id, prob_home, prob_draw, prob_away,
            extra_metrics={
                "nhl_game_id": nhl_id,
                "starts_at": game["starts_at"],
                "home_team": game["home_team"],
                "away_team": game["away_team"],
                "home_elo": round(home_rating, 1),
                "away_elo": round(away_rating, 1),
                "market": market.upper(),
            },
        ))
    return payloads


def main() -> None:
    parser = argparse.ArgumentParser(description="Prognozy NHL dla nadchodzących meczów")
    parser.add_argument("history_csv", type=Path, help="CSV z zakończonymi meczami")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--upcoming-csv", type=Path, help="CSV z nadchodzącymi meczami")
    source.add_argument("--fetch-upcoming", action="store_true", help="Pobierz terminarz z API NHL")
    parser.add_argument("--market", choices=MARKETS, default="12", help="Domyślnie 12 (MVP)")
    parser.add_argument("--output", type=Path, help="Plik JSON z payloadami")
    parser.add_argument("--id-map", type=Path, help="CSV nhl_id,backend_id")
    parser.add_argument("--send", metavar="BACKEND_URL", help="Wyślij na serwer, np. http://localhost:8080")
    args = parser.parse_args()

    if args.send and not args.id_map:
        parser.error("--send wymaga --id-map (backend potrzebuje swoich match_id, nie ID z NHL)")

    try:
        history = read_matches(args.history_csv)
        if args.fetch_upcoming:
            from .dataloader import upcoming_from_schedule
            upcoming = upcoming_from_schedule()
        else:
            upcoming = read_upcoming(args.upcoming_csv)
        id_map = read_id_map(args.id_map) if args.id_map else None
        payloads = build_predictions(history, upcoming, args.market, id_map)
    except (OSError, ValueError, KeyError, csv.Error) as error:
        parser.error(str(error))

    for p in payloads:
        m = p["extra_metrics"]
        draw = f" | remis {p['prob_draw']:.1%}" if args.market == "1x2" else ""
        print(f"{m['starts_at']} | {m['home_team']} {p['prob_home']:.1%}{draw} | "
              f"{m['away_team']} {p['prob_away']:.1%}")
    print(f"\nPrognoz: {len(payloads)}")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payloads, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Zapisano do {args.output}")

    if args.send:
        sent = 0
        for payload in payloads:
            try:
                send_prediction(args.send, payload)
                sent += 1
            except OSError as error:
                print(f"Błąd wysyłania meczu {payload['match_id']}: {error}")
        print(f"Wysłano {sent}/{len(payloads)} prognoz na {args.send}")


if __name__ == "__main__":
    main()
