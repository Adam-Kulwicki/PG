#!/usr/bin/env python3
"""Tworzenie cech przedmeczowych.

Dane wejściowe: data/processed/{matches,match_stats}.parquet
Plik wynikowy: data/features/matches_features_extended.parquet (domyślnie)

Obejmuje zgodne z wcześniejszą wersją cechy z ruchomego okna, statystyki ogólne
oraz domowe i wyjazdowe z wagami malejącymi w czasie, formę, historyczne Elo rywali
i wygładzone statystyki bezpośrednich spotkań (H2H) z wagami malejącymi w czasie.
Historia jest aktualizowana dopiero po obliczeniu cech całej grupy meczów
rozpoczynających się o tej samej porze.
"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

WINDOWS = (5, 10)
STATS = ("shots", "shots_on_target", "corners", "fouls", "yellow_cards", "red_cards")
FIELDS = ("goals_for", "goals_against", "points", *STATS)
HALF_LIFE = {
    "goals_for": 60.0, "goals_against": 60.0, "points": 45.0,
    "shots": 45.0, "shots_on_target": 45.0, "corners": 45.0,
    "fouls": 60.0, "yellow_cards": 60.0, "red_cards": 90.0,
}


@dataclass(frozen=True)
class Observation:
    date: pd.Timestamp
    venue: str
    values: dict[str, float]
    opponent_elo: float
    own_elo: float
    opponent_id: object


def safe_float(value: object) -> float:
    try:
        converted = float(value)
        return converted if np.isfinite(converted) else float("nan")
    except (ValueError, TypeError, OverflowError):
        return float("nan")


def weighted_mean(past: list[Observation], field: str, date: pd.Timestamp,
                  half_life_days: float) -> tuple[float, int, float]:
    valid = [(p, safe_float(p.values.get(field))) for p in past]
    valid = [(p, value) for p, value in valid if np.isfinite(value)]
    if not valid:
        return float("nan"), 0, 0.0
    ages = np.asarray([(date - p.date).total_seconds() / 86400 for p, _ in valid])
    if (ages < -1e-9).any():
        raise ValueError("Obserwacja z przyszłości przy obliczaniu cech historycznych")
    weights = np.exp2(-ages / half_life_days)
    values = np.asarray([value for _, value in valid])
    sw = float(weights.sum())
    mean = float(np.dot(weights, values) / sw) if sw > 0 else float("nan")
    # Efektywna liczebność próby Kisha (niezmienna przy jednakowym skalowaniu wag).
    neff = float(sw * sw / np.dot(weights, weights)) if sw > 0 else 0.0
    return mean, len(valid), neff


def past_stats(past: list[Observation], date: pd.Timestamp, side: str,
               venue: str, half_lives: dict[str, float]) -> dict[str, float]:
    output: dict[str, float] = {}
    prefix = f"{side}_{venue}"
    subset = past if venue == "overall" else [p for p in past if p.venue == venue]
    output[f"{prefix}_games_history"] = len(subset)
    for field in FIELDS:
        mean, count, neff = weighted_mean(subset, field, date, half_lives[field])
        output[f"{prefix}_{field}_ewm"] = mean
        output[f"{prefix}_{field}_observed"] = count
        output[f"{prefix}_{field}_neff"] = neff
    return output


def h2h_stats(past: list[Observation], date: pd.Timestamp, half_life: float,
              prior_games: float = 4.0) -> dict[str, float]:
    """Statystyki z perspektywy obecnych gospodarzy; prawdopodobieństwa a priori wynoszą po 1/3.

    Wszystkie obserwacje dotyczą spotkań dwóch obecnych klubów. W obserwacji
    zapisana jest perspektywa obecnych gospodarzy, niezależnie od miejsca poprzedniego meczu.
    """
    weights = np.asarray([
        2.0 ** (-(date - p.date).total_seconds() / 86400 / half_life)
        for p in past
    ], dtype=float)
    if (weights < 0).any():
        raise ValueError("Ujemna waga H2H")
    n = len(past)
    mass = float(weights.sum())
    sq = float(np.dot(weights, weights))
    neff = mass * mass / sq if sq else 0.0
    # Jednostajny rozkład a priori klas; wygładzanie uwzględnia efektywną sumę wag obserwacji.
    # Przy braku meczów prawdopodobieństwo każdego wyniku wynosi 1/3.
    outcomes = ["win", "draw", "loss"]
    smoothed = {}
    for outcome in outcomes:
        count = sum(float(w) * (p.values["h2h_result"] == outcome)
                    for w, p in zip(weights, past))
        smoothed[f"h2h_home_{outcome}_prob"] = (count + prior_games / 3.0) / (mass + prior_games)
    diffs = [safe_float(p.values.get("h2h_goal_diff")) for p in past]
    valid = [(w, x) for w, x in zip(weights, diffs) if np.isfinite(x)]
    goal_diff = (float(sum(w * x for w, x in valid) / sum(w for w, _ in valid))
                 if valid and sum(w for w, _ in valid) > 0 else float("nan"))
    return {
        "h2h_games": n, "h2h_weight_mass": mass, "h2h_neff": neff,
        "h2h_home_goal_diff_ewm": goal_diff, **smoothed,
    }


def make_features(matches: pd.DataFrame, stats: pd.DataFrame,
                  history_size: int = 30, h2h_half_life: float = 365.0,
                  half_lives: dict[str, float] | None = None) -> pd.DataFrame:
    if history_size < max(WINDOWS):
        raise ValueError(f"history_size musi wynosić co najmniej {max(WINDOWS)}")
    if h2h_half_life <= 0:
        raise ValueError("h2h_half_life musi być dodatnie")
    half_lives = dict(HALF_LIFE if half_lives is None else half_lives)
    if set(half_lives) != set(FIELDS) or any(v <= 0 for v in half_lives.values()):
        raise ValueError("half_lives musi zawierać dodatnią wartość dla każdego pola")
    for frame, name in ((matches, "matches"), (stats, "match_stats")):
        if "match_id" not in frame:
            raise ValueError(f"Brak match_id w {name}")
        if frame["match_id"].isna().any() or frame["match_id"].duplicated().any():
            raise ValueError(f"Powtórzone lub brakujące match_id w {name}")
    m = matches.copy()
    m["match_date"] = pd.to_datetime(m["match_date"], utc=True, errors="coerce")
    if m["match_date"].isna().any():
        raise ValueError("Brakująca lub niepoprawna wartość match_date")
    # Zapewnij istnienie wszystkich oczekiwanych kolumn, nawet gdy w API brakowało danej statystyki.
    s = stats.drop(columns=["match_date", "status"], errors="ignore").copy()
    for side in ("home", "away"):
        for stat in STATS:
            col = f"{side}_{stat}"
            if col not in s:
                s[col] = np.nan
    m = m.merge(s, on="match_id", how="left", validate="one_to_one")
    m = m.sort_values(["match_date", "match_id"], kind="stable").reset_index(drop=True)

    history: dict[object, deque[Observation]] = defaultdict(lambda: deque(maxlen=history_size))
    # Historia H2H jest niezależna od ruchomego okna drużyny i również ma ograniczoną długość.
    pair_history: dict[frozenset, deque[Observation]] = defaultdict(lambda: deque(maxlen=30))
    last_played: dict[object, pd.Timestamp] = {}
    rows = []

    for kick, group in m.groupby("match_date", sort=True):
        pending: list[tuple[object, Observation]] = []
        pending_pairs: list[tuple[frozenset, Observation]] = []
        for _, r in group.iterrows():
            home, away = r["home_participant_id"], r["away_participant_id"]
            if pd.isna(home) or pd.isna(away) or home == away:
                raise ValueError(f"Niepoprawne identyfikatory drużyn w meczu {r['match_id']}")
            home_elo = safe_float(r.get("home_elo", np.nan))
            away_elo = safe_float(r.get("away_elo", np.nan))
            row = {
                "match_id": r["match_id"], "match_date": kick,
                "season": r["season"], "competition_name": r["competition_name"],
                "home_participant_id": home, "away_participant_id": away,
                "home_name": r["home_name"], "away_name": r["away_name"],
                "status": r["status"], "home_goals": r["home_score"],
                "away_goals": r["away_score"], "result": r["derived_result"],
                "home_elo": home_elo, "away_elo": away_elo,
                "elo_diff": home_elo - away_elo if np.isfinite(home_elo) and np.isfinite(away_elo) else np.nan,
            }
            for side, team, venue in (("home", home, "home"), ("away", away, "away")):
                past = list(history[team])
                row[f"{side}_previous_games"] = len(past)
                last = last_played.get(team)
                row[f"{side}_rest_days"] = ((kick - last).total_seconds() / 86400
                                            if last is not None else np.nan)
                for window in WINDOWS:
                    subset = past[-window:]
                    row[f"{side}_games_last{window}"] = len(subset)
                    for field in FIELDS:
                        vals = [safe_float(p.values.get(field)) for p in subset]
                        vals = [x for x in vals if np.isfinite(x)]
                        row[f"{side}_{field}_avg{window}"] = float(np.mean(vals)) if vals else np.nan
                        if field in STATS:
                            row[f"{side}_{field}_observed{window}"] = len(vals)
                # Dodaj średnie z wagami malejącymi w czasie dla formy ogólnej i formy w danym miejscu rozgrywania meczu.
                row.update(past_stats(past, kick, side, "overall", half_lives))
                row.update(past_stats(past, kick, side, venue, half_lives))
                # Historyczna siła rywali: wyłącznie Elo sprzed wcześniejszych meczów, bez obecnego Elo.
                opp_valid = [(p, p.opponent_elo) for p in past if np.isfinite(p.opponent_elo)]
                if opp_valid:
                    opp_obs = [Observation(p.date, p.venue, {"opp_elo": v}, np.nan, np.nan, p.opponent_id)
                               for p, v in opp_valid]
                    opp_mean, opp_count, _ = weighted_mean(opp_obs, "opp_elo", kick, 90)
                else:
                    opp_mean, opp_count = np.nan, 0
                row[f"{side}_opponent_elo_ewm"] = opp_mean
                row[f"{side}_opponent_elo_observed"] = opp_count
                # Kontekst dla nowych drużyn i beniaminków z zachowaniem informacji o krótkiej historii.
                row[f"{side}_{venue}_previous_games"] = sum(p.venue == venue for p in past)
            pair = frozenset((home, away))
            prior_h2h = []
            for p in pair_history[pair]:
                # Tożsamość gospodarzy poprzedniego meczu zapisano w opponent_id; zmień perspektywę
                # na obecnych gospodarzy, nawet jeśli w poprzednim meczu role drużyn były odwrócone.
                same_home = p.opponent_id == home
                goals_diff = p.values["h2h_goal_diff"] * (1 if same_home else -1)
                outcome = "win" if goals_diff > 0 else "loss" if goals_diff < 0 else "draw"
                prior_h2h.append(Observation(p.date, p.venue,
                                             {"h2h_goal_diff": goals_diff, "h2h_result": outcome},
                                             np.nan, np.nan, p.opponent_id))
            row.update(h2h_stats(prior_h2h, kick, h2h_half_life))
            rows.append(row)

            finished = (r["status"] == "FINISHED" and
                        pd.notna(r["home_score"]) and pd.notna(r["away_score"]))
            if not finished:
                continue
            hg, ag = int(r["home_score"]), int(r["away_score"])
            for team, opponent, own, conceded, venue, side, ownelo, oppelo in (
                (home, away, hg, ag, "home", "home", home_elo, away_elo),
                (away, home, ag, hg, "away", "away", away_elo, home_elo),
            ):
                values = {"goals_for": own, "goals_against": conceded,
                          "points": 3 if own > conceded else 1 if own == conceded else 0}
                for stat in STATS:
                    values[stat] = safe_float(r.get(f"{side}_{stat}", np.nan))
                pending.append((team, Observation(kick, venue, values, oppelo, ownelo, opponent)))
            pending_pairs.append((pair, Observation(kick, "home", {"h2h_goal_diff": hg - ag},
                                                     np.nan, np.nan, home)))
        # Historia cechy nie może zawierać obecnego meczu ani spotkań rozpoczynających się o tej samej porze.
        for team, obs in pending:
            history[team].append(obs)
            last_played[team] = kick
        for pair, obs in pending_pairs:
            pair_history[pair].append(obs)

    result = pd.DataFrame(rows)
    if len(result) != len(matches) or result["match_id"].duplicated().any():
        raise AssertionError("Podczas tworzenia cech pominięto lub powielono mecz")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--output", type=Path, default=Path("data/features/matches_features_extended.parquet"))
    parser.add_argument("--history-size", type=int, default=30)
    parser.add_argument("--h2h-half-life", type=float, default=365.0)
    args = parser.parse_args()
    matches = pd.read_parquet(args.input_dir / "matches.parquet")
    stats = pd.read_parquet(args.input_dir / "match_stats.parquet")
    features = make_features(matches, stats, history_size=args.history_size,
                             h2h_half_life=args.h2h_half_life)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    features.to_parquet(args.output, index=False)
    print(f"Zapisano {len(features)} meczów i {len(features.columns)} kolumn w {args.output}")
    print("Sezony:", features.groupby("season").size().to_dict())
    print("Brakujące Elo: {:.1%}".format(features["elo_diff"].isna().mean()))
    print("Nowe cechy: statystyki drużyn z wagami malejącymi w czasie, podział na mecze domowe i wyjazdowe, H2H i Elo rywali")


if __name__ == "__main__":
    main()
