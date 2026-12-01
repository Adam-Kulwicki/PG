"""Sprawdza archiwum prognoz i ocenę po zakończeniu meczów."""

import json
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from math import log
from pathlib import Path
from tempfile import TemporaryDirectory

from ..evaluation.monitor import archive_cycle, summarize
from ..runtime.predict import fair_odds, predict_matches
from .test_live import match_payload
from .test_update import HOUR, START, finished_match, trained_state
from ..runtime.update import reconcile_results


SOURCE = "http://pg.test"


class MonitorTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "monitor.sqlite3"
        self.model = trained_state()

    def forecast(self, at, probability, *, match_id=2):
        forecast, = predict_matches(
            self.model, [match_payload(match_id, START + 2 * HOUR, 11, 12)], at
        )
        return replace(
            forecast, probability_a=probability, probability_b=1 - probability,
            fair_odds_a=fair_odds(probability), fair_odds_b=fair_odds(1 - probability),
        )

    def forecast_count(self):
        with closing(sqlite3.connect(self.db)) as connection:
            return connection.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0]

    def test_selects_latest_strictly_pre_match_forecast_even_after_team_order_changes(self):
        early = self.forecast(START, 0.6)
        latest = self.forecast(START + HOUR / 2, 0.8)
        exactly_at_actual_start = self.forecast(START + HOUR, 0.99)
        archive_cycle(self.db, SOURCE, self.model, [early, latest, exactly_at_actual_start])
        archive_cycle(self.db, SOURCE, self.model, [latest])
        self.assertEqual(self.forecast_count(), 3)
        self.assertEqual(summarize(self.db, SOURCE), {})

        updated, _ = reconcile_results(
            self.model, [finished_match(2, START + HOUR, "AWAY", home=12, away=11)], START + 3 * HOUR
        )
        archive_cycle(self.db, SOURCE, updated, [])
        ((name, version, config), (metrics, bins)), = summarize(self.db, SOURCE).items()
        self.assertEqual((name, version, json.loads(config)["parameters"]["k_factor"]), ("Elo_CS2", "1.0", 32))
        self.assertEqual(metrics.matches, 1)
        self.assertEqual(metrics.accuracy, 1)
        self.assertAlmostEqual(metrics.brier_score, (0.8 - 1) ** 2)
        self.assertAlmostEqual(metrics.log_loss, -log(0.8))
        self.assertAlmostEqual(metrics.brier_skill_score, 0.84)
        self.assertEqual((bins[8].matches, bins[8].wins, bins[8].total_probability), (1, 1, 0.8))
        self.assertEqual(summarize(self.db, "http://inne-pg.test"), {})

    def test_recomputes_scores_after_correction_and_removes_cancelled_matches(self):
        archive_cycle(self.db, SOURCE, self.model, [self.forecast(START, 1.0)])
        kickoff = START + 2 * HOUR
        model, _ = reconcile_results(self.model, [finished_match(2, kickoff)], START + 3 * HOUR)
        archive_cycle(self.db, SOURCE, model, [])
        (metrics, bins), = summarize(self.db, SOURCE).values()
        self.assertEqual(metrics.accuracy, 1)
        self.assertEqual(bins[9].matches, 1)

        model, _ = reconcile_results(model, [finished_match(2, kickoff, "AWAY")], START + 4 * HOUR)
        archive_cycle(self.db, SOURCE, model, [])
        (metrics, _), = summarize(self.db, SOURCE).values()
        self.assertEqual(metrics.accuracy, 0)
        self.assertEqual(metrics.brier_score, 1)
        cancelled = {**match_payload(2, kickoff, 11, 12), "status": "CANCELLED"}
        model, _ = reconcile_results(model, [cancelled], START + 5 * HOUR)
        archive_cycle(self.db, SOURCE, model, [])
        self.assertEqual(summarize(self.db, SOURCE), {})
        self.assertEqual(self.forecast_count(), 1)

    def test_failed_archive_rolls_back_the_batch(self):
        archive_cycle(self.db, SOURCE, self.model, [self.forecast(START, 0.5)])
        valid = self.forecast(START + HOUR / 2, 0.6)
        invalid = replace(valid, match_id=3, probability_a=1.5)
        with self.assertRaises(sqlite3.IntegrityError):
            archive_cycle(self.db, SOURCE, self.model, [valid, invalid])
        self.assertEqual(self.forecast_count(), 1)

    def test_refuses_forecast_generated_before_model_cutoff(self):
        forecast = replace(self.forecast(START, 0.5), predicted_at=START - HOUR)
        with self.assertRaisesRegex(ValueError, "Niezgodny czas prognozy"):
            archive_cycle(self.db, SOURCE, self.model, [forecast])
        self.assertFalse(self.db.exists())

    def test_does_not_score_a_reused_id_with_different_teams(self):
        archive_cycle(self.db, SOURCE, self.model, [self.forecast(START, 0.7)])
        updated, _ = reconcile_results(
            self.model, [finished_match(2, START + 2 * HOUR, away=99)], START + 3 * HOUR
        )
        archive_cycle(self.db, SOURCE, updated, [])
        self.assertEqual(summarize(self.db, SOURCE), {})


if __name__ == "__main__":
    unittest.main()
