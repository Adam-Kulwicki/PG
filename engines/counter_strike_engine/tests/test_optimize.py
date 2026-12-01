"""Testy konfiguracji Elo, chronologii i raportów optymalizacji."""

import csv
import io
import json
import math
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from ..core.elo import EloParameters, decay_rating, form_rating_bonus, update_ratings, win_probability
from ..evaluation.replay import read_events, replay_events
from ..evaluation.report import ScoreAccumulator, report


VALIDATION_FROM = "2025-12-31T00:00:00Z"
TEST_FROM = "2026-01-01T00:00:00Z"
MATCHES = (
    ("m1", "2025-12-27T09:00:00Z", "2025-12-27T12:00:00Z", "a", 2, 0),
    ("m2", "2025-12-28T09:00:00Z", "2025-12-28T12:00:00Z", "a", 2, 1),
    ("m3", "2025-12-29T09:00:00Z", "2025-12-29T12:00:00Z", "a", 2, 0),
    ("m4", "2025-12-30T09:00:00Z", "2025-12-30T12:00:00Z", "a", 2, 1),
    ("m5", VALIDATION_FROM, "2025-12-31T03:00:00Z", "a", 2, 0),
    ("m6", "2025-12-31T14:00:00Z", "2025-12-31T17:00:00Z", "a", 2, 1),
    ("m7", TEST_FROM, "2026-01-01T03:00:00Z", "b", 1, 2),
    ("m8", "2026-01-01T01:00:00Z", "2026-01-01T04:00:00Z", "b", 0, 2),
)


def timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def write_history(path: Path, matches=MATCHES) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow((
            "match_id", "starts_at", "result_available_at", "team_a_id", "team_b_id",
            "winner_team_id", "maps_won_a", "maps_won_b",
        ))
        writer.writerows(
            (match_id, start, available, "a", "b", winner, maps_a, maps_b)
            for match_id, start, available, winner, maps_a, maps_b in matches
        )


class EloTests(unittest.TestCase):
    def test_configurable_elo_functions(self):
        self.assertAlmostEqual(win_probability(1600, 1400, elo_scale=200), 10 / 11)
        self.assertEqual(decay_rating(1600, 30, 30, initial_rating=1000), 1300)
        self.assertAlmostEqual(form_rating_bonus([0.6], 3, form_elo_weight=100), 20)
        self.assertEqual(update_ratings(1500, 1500, True, map_score=(2, 0)), (1520, 1480))
        self.assertEqual(
            update_ratings(1500, 1500, True, map_score=(2, 0), k_factor=64, score_margin_weight=1),
            (1548, 1452),
        )

    def test_configurable_replay_preserves_default_state(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / "history.csv"
            write_history(history, MATCHES[:2])
            events = read_events(history)

        before = replay_events(events)
        parameters = EloParameters(
            k_factor=64, initial_rating=1000, elo_scale=200, score_margin_weight=0.5, form_elo_weight=40,
        )
        predictions, ratings = replay_events(
            events, score_margin=True, form_window=1, parameters=parameters
        )
        self.assertEqual(predictions[0].probability_a, 0.5)
        # Pierwsza seria daje 40 pkt Elo i 20 pkt korekty formy każdej drużynie w przeciwnych kierunkach.
        self.assertAlmostEqual(predictions[1].probability_a, 1 / (1 + 10 ** (-120 / 200)))
        self.assertAlmostEqual(ratings["a"] + ratings["b"], 2000)
        self.assertEqual(replay_events(events), before)

    def test_equal_timestamp_filters_and_streams_predictions(self):
        start_of_validation = "2026-01-01T00:00:00Z"
        matches = (
            ("m1", "2025-12-31T23:00:00Z", start_of_validation, "a", 2, 0),
            ("m2", start_of_validation, "2026-01-01T02:00:00Z", "b", 0, 2),
            ("m3", "2026-01-01T01:00:00Z", "2026-01-01T03:00:00Z", "b", 1, 2),
        )
        with TemporaryDirectory() as folder:
            history = Path(folder) / "history.csv"
            write_history(history, matches)
            events = read_events(history)

        observed = []
        retained, _ = replay_events(
            events, score_margin=True, form_window=1,
            prediction_from=timestamp(start_of_validation), on_prediction=observed.append,
        )
        self.assertEqual(retained, [])
        self.assertEqual([prediction.match_id for prediction in observed], ["m2", "m3"])
        # Dokładnie o północy powstaje prognoza, a wynik m1 zmienia dopiero następne przewidywania.
        self.assertEqual(observed[0].probability_a, 0.5)
        self.assertGreater(observed[1].probability_a, 0.5)


class MetricsTests(unittest.TestCase):
    def test_metrics_and_half_credit_for_ties(self):
        scores = ScoreAccumulator()
        for prediction, won in ((0.8, True), (0.5, False), (0.25, True)):
            scores.add(prediction, won)
        metrics = scores.metrics()

        expected_brier = (0.2**2 + 0.5**2 + 0.75**2) / 3
        self.assertEqual(metrics.matches, 3)
        self.assertAlmostEqual(metrics.accuracy, (1 + 0.5) / 3)
        self.assertAlmostEqual(metrics.brier_score, expected_brier)
        self.assertAlmostEqual(metrics.log_loss, -math.log(0.8 * 0.5 * 0.25) / 3)
        self.assertAlmostEqual(metrics.brier_skill_score, 1 - expected_brier / 0.25)


class OptimizeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.history = self.folder / "history.csv"
        self.results_output = self.folder / "optimization_results.csv"
        self.best_output = self.folder / "best_params.json"
        write_history(self.history)

    def run_optimizer(self, validation_from=VALIDATION_FROM, metric="log-loss"):
        return subprocess.run(
            [
                sys.executable, "-B", "-m", "counter_strike_engine.training.optimize", str(self.history),
                "--validation-from", validation_from, "--test-from", TEST_FROM, "--metric", metric,
                "--k-factors", "16,64", "--half-life-days", "none", "--score-margin-weights", "0",
                "--form-windows", "0", "--form-elo-weights", "25",
                "--output", str(self.results_output), "--best-output", str(self.best_output),
            ],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True, text=True,
        )

    def test_validation_selection_is_independent_of_test_outcomes(self):
        initial = self.run_optimizer()
        self.assertEqual(initial.returncode, 0, initial.stderr)
        first = json.loads(self.best_output.read_text(encoding="utf-8"))
        first_results = self.results_output.read_bytes()
        with self.results_output.open(encoding="utf-8", newline="") as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), 2)

        self.assertEqual(
            [first["periods"][name]["matches"] for name in ("training", "validation", "test")],
            [4, 2, 2],
        )
        self.assertEqual(timestamp(first["periods"]["validation"]["first_match_at"]), timestamp(VALIDATION_FROM))
        self.assertEqual(timestamp(first["periods"]["test"]["first_match_at"]), timestamp(TEST_FROM))
        self.assertEqual(first["parameters"]["k_factor"], 64)
        self.assertEqual(first["test"]["previously_analyzed_matches"], 2)
        self.assertEqual(first["experiment"]["accuracy_tie_credit"], 0.5)
        self.assertGreater(first["test"]["selected"]["log_loss"], first["test"]["classic_elo"]["log_loss"])
        self.assertEqual(first["test"]["uniform_50_50"]["accuracy"], 0.5)
        self.assertEqual(first["test"]["uniform_50_50"]["brier_skill_score"], 0)

        # Odwracamy wyłącznie wyniki z testu. Ranking walidacyjny powinien pozostać identyczny.
        flipped = tuple((match_id, start, available, "a", maps_b, maps_a)
                        for match_id, start, available, _, maps_a, maps_b in MATCHES[-2:])
        write_history(self.history, MATCHES[:-2] + flipped)
        updated = self.run_optimizer()
        self.assertEqual(updated.returncode, 0, updated.stderr)
        second = json.loads(self.best_output.read_text(encoding="utf-8"))
        self.assertEqual(first["parameters"], second["parameters"])
        self.assertEqual(first["validation"], second["validation"])
        self.assertEqual(first_results, self.results_output.read_bytes())
        self.assertLess(second["test"]["selected"]["log_loss"], first["test"]["selected"]["log_loss"])

    def test_result_available_at_test_start_is_excluded_from_validation(self):
        late_match = ("late", "2025-12-31T22:00:00Z", TEST_FROM, "a", 2, 0)
        write_history(self.history, MATCHES[:-2] + (late_match,) + MATCHES[-2:])
        initial = self.run_optimizer()
        self.assertEqual(initial.returncode, 0, initial.stderr)
        first = json.loads(self.best_output.read_text(encoding="utf-8"))
        self.assertEqual(first["periods"]["validation"]["matches"], 3)
        self.assertEqual(first["periods"]["validation"]["scored_matches"], 2)
        self.assertEqual(first["periods"]["validation"]["excluded_results_at_or_after_test_from"], 1)
        self.assertEqual(first["validation"]["matches"], 2)

        # Jedyny zmieniony wynik pojawia się po prognozie m7, a przed prognozą m8.
        flipped = (*late_match[:3], "b", 0, 2)
        write_history(self.history, MATCHES[:-2] + (flipped,) + MATCHES[-2:])
        updated = self.run_optimizer()
        self.assertEqual(updated.returncode, 0, updated.stderr)
        second = json.loads(self.best_output.read_text(encoding="utf-8"))
        self.assertEqual(first["parameters"], second["parameters"])
        self.assertEqual(first["validation"], second["validation"])
        self.assertLess(second["test"]["selected"]["log_loss"], first["test"]["selected"]["log_loss"])

    def test_validation_metric_changes_the_selected_configuration(self):
        validation_start = timestamp(VALIDATION_FROM)
        starts = [validation_start - timedelta(days=4 - index) for index in range(4)]
        starts += [validation_start + timedelta(hours=3 * index) for index in range(6)]
        winners = ("b", "b", "b", "a", "a", "a", "a", "a", "b", "a")
        history = tuple(
            (
                f"choice-{index}", start.isoformat(), (start + timedelta(hours=2)).isoformat(),
                winner, 2 if winner == "a" else 0, 2 if winner == "b" else 0,
            )
            for index, (start, winner) in enumerate(zip(starts, winners))
        )
        write_history(self.history, history + MATCHES[-2:])

        for metric, expected_k in (("log-loss", 16), ("brier", 64)):
            with self.subTest(metric=metric):
                result = self.run_optimizer(metric=metric)
                self.assertEqual(result.returncode, 0, result.stderr)
                best = json.loads(self.best_output.read_text(encoding="utf-8"))
                self.assertEqual(best["experiment"]["metric"], metric)
                self.assertEqual(best["validation"]["matches"], 6)
                self.assertEqual(best["parameters"]["k_factor"], expected_k)

    def test_empty_training_period_is_rejected(self):
        result = self.run_optimizer(validation_from=MATCHES[0][1])
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.results_output.exists())
        self.assertFalse(self.best_output.exists())

    def test_default_report_matches_previous_forecasts_and_metrics(self):
        output = self.folder / "predictions.csv"
        console = io.StringIO()
        with redirect_stdout(console):
            report(self.history, output, timestamp(TEST_FROM), 90, score_margin=True, form_window=3)

        with output.open(encoding="utf-8", newline="") as stream:
            predictions = list(csv.DictReader(stream))
        self.assertEqual([prediction["match_id"] for prediction in predictions], ["m7", "m8"])
        self.assertAlmostEqual(float(predictions[0]["prob_a_elo"]), 0.7080773229265044)
        self.assertAlmostEqual(float(predictions[0]["prob_a_decay"]), 0.7052968070833993)
        self.assertAlmostEqual(float(predictions[0]["prob_a_enhanced"]), 0.7590808545004644)
        for brier, log_loss in (
            ("0.501373", "1.231266"), ("0.497403", "1.221688"),
            ("0.250000", "0.693147"), ("0.576161", "1.423177"),
        ):
            self.assertRegex(console.getvalue(), rf"{brier}\s+{log_loss}")


if __name__ == "__main__":
    unittest.main()
