"""Odtwarza historię meczów NHL z lokalnego CSV i liczy prognozy Elo.

Prognoza dla meczu powstaje PRZED aktualizacją ratingów tym meczem,
więc model nigdy nie korzysta z wyników z przyszłości (brak data leakage).
"""

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .elo import (
    END_TYPES,
    INITIAL_RATING,
    regress_to_mean,
    three_way_probabilities,
    two_way_probabilities,
    update_ratings,
)


MATCH_COLUMNS = (
    "match_id", "starts_at", "season", "home_team", "away_team",
    "home_goals", "away_goals", "end_type",
)
MARKETS = ("1x2", "12")


@dataclass(frozen=True)
class Match:
    match_id: str
    starts_at: datetime
    season: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    end_type: str  # REG / OT / SO

    def outcome(self, market: str) -> str:
        """Wynik w kategoriach rynku: H (gospodarz), D (remis po 60 min), A (gość)."""
        if market == "1x2" and self.end_type != "REG":
            return "D"
        return "H" if self.home_goals > self.away_goals else "A"


@dataclass(frozen=True)
class Prediction:
    match: Match
    prob_home: float
    prob_draw: float
    prob_away: float


def read_matches(path: Path) -> list[Match]:
    """Wczytuje i waliduje CSV z historią. Zwraca mecze posortowane chronologicznie."""
    matches = []
    seen_ids = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        missing = set(MATCH_COLUMNS).difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Brak kolumn w {path} ({', '.join(sorted(missing))})")

        for row in reader:
            try:
                values = {column: (row[column] or "").strip() for column in MATCH_COLUMNS}
                if not all(values.values()):
                    raise ValueError("Brakuje wartości w jednej z wymaganych kolumn")
                if values["match_id"] in seen_ids:
                    raise ValueError(f"Powtórzony identyfikator meczu {values['match_id']}")
                if values["home_team"] == values["away_team"]:
                    raise ValueError("Gospodarz i gość muszą być różnymi drużynami")
                end_type = values["end_type"].upper()
                if end_type not in END_TYPES:
                    raise ValueError(f"end_type musi być jednym z {END_TYPES}")
                starts_at = datetime.fromisoformat(values["starts_at"].replace("Z", "+00:00"))
                if starts_at.tzinfo is None:
                    raise ValueError("Czas musi zawierać strefę czasową")
                match = Match(
                    match_id=values["match_id"],
                    starts_at=starts_at,
                    season=values["season"],
                    home_team=values["home_team"],
                    away_team=values["away_team"],
                    home_goals=int(values["home_goals"]),
                    away_goals=int(values["away_goals"]),
                    end_type=end_type,
                )
            except ValueError as error:
                raise ValueError(f"{path}, wiersz {reader.line_num}. {error}") from error
            seen_ids.add(match.match_id)
            matches.append(match)

    return sorted(matches, key=lambda m: (m.starts_at, m.match_id))


def replay_matches(
    matches: list[Match], market: str = "1x2"
) -> tuple[list[Prediction], dict[str, float]]:
    """Zwraca prognozy przedmeczowe i ratingi na koniec odtworzenia."""
    if market not in MARKETS:
        raise ValueError(f"Rynek musi być jednym z {MARKETS}")
    probabilities = three_way_probabilities if market == "1x2" else two_way_probabilities

    ratings: dict[str, float] = {}
    last_season: dict[str, str] = {}
    predictions: list[Prediction] = []

    for match in matches:
        for team in (match.home_team, match.away_team):
            rating = ratings.get(team, INITIAL_RATING)
            # Pierwszy mecz drużyny w nowym sezonie: częściowy powrót do średniej.
            if team in last_season and last_season[team] != match.season:
                rating = regress_to_mean(rating)
            ratings[team] = rating
            last_season[team] = match.season

        home_rating, away_rating = ratings[match.home_team], ratings[match.away_team]
        prob_home, prob_draw, prob_away = probabilities(home_rating, away_rating)
        predictions.append(Prediction(match, prob_home, prob_draw, prob_away))

        try:
            ratings[match.home_team], ratings[match.away_team] = update_ratings(
                home_rating, away_rating, match.home_goals, match.away_goals, match.end_type
            )
        except ValueError as error:
            raise ValueError(f"Mecz {match.match_id}. {error}") from error

    return predictions, ratings


def replay(path: Path, market: str = "1x2") -> None:
    """Wypisuje prognozy przedmeczowe, wyniki i końcowy ranking."""
    predictions, ratings = replay_matches(read_matches(path), market)
    for p in predictions:
        m = p.match
        draw = f" | remis {p.prob_draw:.1%}" if market == "1x2" else ""
        print(
            f"{m.match_id} | {m.home_team} {p.prob_home:.1%}{draw} | {m.away_team} {p.prob_away:.1%}"
            f" | wynik {m.home_goals}:{m.away_goals} {m.end_type}"
        )
    print("\nKońcowe ratingi Elo")
    for team, rating in sorted(ratings.items(), key=lambda e: (-e[1], e[0])):
        print(f"{team}  {rating:.1f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Odtwórz prognozy Elo z historii meczów NHL")
    parser.add_argument("history_csv", type=Path, help="Ścieżka do CSV z meczami")
    parser.add_argument("--market", choices=MARKETS, default="1x2", help="Rynek: 1x2 lub 12")
    args = parser.parse_args()
    try:
        replay(args.history_csv, args.market)
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))
