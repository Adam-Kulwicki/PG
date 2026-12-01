"""Ocena jakości prognoz: Brier score i log loss (w obu mniej = lepiej).

Dla rynku 1X2 Brier score jest wieloklasowy: suma kwadratów błędów
dla trzech wyników (H, D, A). Model jest porównywany z dwoma punktami odniesienia:
- "równe szanse": każdy wynik tak samo prawdopodobny,
- "częstości": stałe częstości wyników z okresu przed testem
  (np. gospodarz wygrywa ~ 40%, remis ~ 23%, gość ~ 37%). Elo musi to pobić,
  żeby miało sens.

Accuracy (w procentach, więcej = lepiej) to odsetek meczów, w których model
dał większe szanse drużynie, która ostatecznie wygrała (łącznie z dogrywką
i karnymi). Liczone tak samo dla obu rynków, więc można je porównać
z accuracy innych silników (np. CS2). Przy równych szansach liczymy pół trafienia.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime
from math import log
from pathlib import Path
from statistics import fmean

from .replay import MARKETS, Prediction, read_matches, replay_matches


OUTCOMES = ("H", "D", "A")


def scores(probabilities: list[tuple[float, float, float]], outcomes: list[str]) -> tuple[float, float]:
    """Zwraca (Brier score, log loss) dla listy prognoz (H, D, A) i wyników."""
    brier_values, log_values = [], []
    for probs, outcome in zip(probabilities, outcomes):
        actual = [1.0 if o == outcome else 0.0 for o in OUTCOMES]
        brier_values.append(sum((p - a) ** 2 for p, a in zip(probs, actual)))
        log_values.append(-log(max(probs[OUTCOMES.index(outcome)], 1e-15)))
    return fmean(brier_values), fmean(log_values)


def winner_accuracy(probabilities: list[tuple[float, float, float]], home_won: list[bool]) -> float:
    """Odsetek meczów, w których faworyt modelu (gospodarz albo gość) wygrał mecz."""
    hits = []
    for (prob_home, _, prob_away), won in zip(probabilities, home_won):
        if prob_home == prob_away:
            hits.append(0.5)
        else:
            hits.append(1.0 if (prob_home > prob_away) == won else 0.0)
    return fmean(hits)


def report(history: Path, test_from: datetime, market: str, output: Path | None) -> None:
    if test_from.tzinfo is None:
        raise ValueError("Początek oceny musi zawierać strefę czasową")

    # Ratingi budujemy na całej historii, oceniamy tylko mecze od test_from.
    predictions, _ = replay_matches(read_matches(history), market)
    train = [p for p in predictions if p.match.starts_at < test_from]
    test = [p for p in predictions if p.match.starts_at >= test_from]
    if not test:
        raise ValueError("Brak meczów w okresie oceny")

    outcomes = [p.match.outcome(market) for p in test]
    labels = OUTCOMES if market == "1x2" else ("H", "A")

    uniform = tuple(1.0 / len(labels) if o in labels else 0.0 for o in OUTCOMES)
    counts = Counter(p.match.outcome(market) for p in train)
    total = sum(counts.values())
    frequencies = (
        tuple(counts[o] / total for o in OUTCOMES) if total else uniform
    )

    models = {
        "Elo": [(p.prob_home, p.prob_draw, p.prob_away) for p in test],
        "Równe szanse": [uniform] * len(test),
        "Częstości (z okresu treningowego)": [frequencies] * len(test),
    }

    home_won = [p.match.home_goals > p.match.away_goals for p in test]

    print(f"Rynek {market.upper()}")
    print(f"Mecze treningowe (przed {test_from.isoformat()}): {len(train)}")
    print(f"Mecze testowe (od {test_from.isoformat()}): {len(test)}")
    print(f"{'Model':<36} {'Accuracy':>10} {'Brier score':>12} {'Log loss':>12}")
    for name, probs in models.items():
        brier, log_loss = scores(probs, outcomes)
        accuracy = winner_accuracy(probs, home_won)
        print(f"{name:<36} {accuracy:>10.1%} {brier:>12.6f} {log_loss:>12.6f}")

    if output is not None:
        write_csv(output, test)
        print(f"\nCSV zapisano w {output}")


def write_csv(output: Path, predictions: list[Prediction]) -> None:
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "match_id", "starts_at", "home_team", "away_team",
            "prob_home", "prob_draw", "prob_away", "home_goals", "away_goals", "end_type",
        ])
        for p in predictions:
            m = p.match
            writer.writerow([
                m.match_id, m.starts_at.isoformat(), m.home_team, m.away_team,
                f"{p.prob_home:.6f}", f"{p.prob_draw:.6f}", f"{p.prob_away:.6f}",
                m.home_goals, m.away_goals, m.end_type,
            ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Oceń prognozy Elo dla NHL")
    parser.add_argument("history_csv", type=Path)
    parser.add_argument("--test-from", required=True, help="Początek oceny, ISO 8601 ze strefą")
    parser.add_argument("--market", choices=MARKETS, default="1x2")
    parser.add_argument("--output", type=Path, help="Opcjonalny CSV z prognozami")
    args = parser.parse_args()
    try:
        report(
            args.history_csv,
            datetime.fromisoformat(args.test_from.replace("Z", "+00:00")),
            args.market,
            args.output,
        )
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))
