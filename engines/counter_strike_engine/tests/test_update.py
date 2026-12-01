"""Sprawdza kolejność i trwałość aktualizacji Elo z odpowiedzi PG."""

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ..runtime import update
from ..core.model import ModelConfiguration, lock_model
from ..evaluation.replay import build_model_state, match_events, read_events, sort_events
from .test_live import match_payload, write_history
from ..training.train import load_model_state, save_model_state
from ..runtime.update import reconcile_results, refresh_model


START = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def finished_match(match_id, kickoff, winner="HOME", *, result_at=None, home=11, away=12):
    match = {
        **match_payload(match_id, kickoff, home, away),
        "status": "FINISHED",
        "winner": winner,
        "home_score": 2 if winner == "HOME" else 0,
        "away_score": 2 if winner == "AWAY" else 0,
    }
    if result_at is not None:
        match["result_available_at"] = result_at.isoformat()
    return match


def trained_state(config=ModelConfiguration()):
    return build_model_state(list(match_events({
        "match_id": "1", "starts_at": (START - 3 * HOUR).isoformat(),
        "result_available_at": (START - HOUR).isoformat(),
        "team_a_id": "11", "team_b_id": "12", "winner_team_id": "11",
        "maps_won_a": "2", "maps_won_b": "0",
    })), config, START)


class UpdateTests(unittest.TestCase):
    def assert_matches_full_replay(self, model):
        events = sort_events([
            event for match in model.result_history.values() for event in match_events(match)
        ])
        expected = build_model_state(events, model.configuration, model.as_of)
        self.assertEqual(model.ratings, expected.ratings)
        self.assertEqual(model.recent_form, expected.recent_form)
        self.assertEqual(model.processed_results, expected.processed_results)

    def test_applies_new_results_in_chronological_order_without_duplicates(self):
        model = trained_state(ModelConfiguration(form_window=3, score_margin=True))
        matches = [
            finished_match(3, START, result_at=START + 3 * HOUR),
            finished_match(2, START, "AWAY", result_at=START + 2 * HOUR),
        ]
        updated, summary = reconcile_results(model, matches, START + 4 * HOUR)
        self.assertEqual(list(updated.processed_results), ["1", "2", "3"])
        self.assertEqual(summary.added, 2)
        self.assertFalse(summary.replayed)
        self.assertEqual(set(model.processed_results), {"1"})
        self.assert_matches_full_replay(updated)

        repeated, summary = reconcile_results(updated, matches, START + 5 * HOUR)
        self.assertIs(repeated, updated)
        self.assertEqual(summary.added, 0)

    def test_late_result_with_earlier_reported_time_triggers_replay(self):
        model = trained_state()
        match = finished_match(2, START - 4 * HOUR, "AWAY", result_at=START - 2 * HOUR)
        updated, summary = reconcile_results(model, [match], START + HOUR)
        self.assertTrue(summary.replayed)
        self.assertEqual(list(updated.processed_results), ["2", "1"])
        self.assert_matches_full_replay(updated)

    def test_late_observation_reconstructs_form_at_start(self):
        model = trained_state(ModelConfiguration(form_window=3))
        match = finished_match(2, START - 2 * HOUR, "AWAY")
        observed_at = START + HOUR
        updated, summary = reconcile_results(model, [match], observed_at)
        self.assertTrue(summary.replayed)
        self.assertEqual(updated.processed_results["2"], observed_at)
        self.assertEqual(updated.recent_form["11"][1], (START - 2 * HOUR, "2", -0.5))
        self.assert_matches_full_replay(updated)

    def test_correction_replaces_result_at_time_of_observation(self):
        model = trained_state()
        correction = finished_match(1, START - 3 * HOUR, "AWAY", result_at=START - HOUR)
        observed_at = START + HOUR
        updated, summary = reconcile_results(model, [correction], observed_at)
        self.assertEqual((summary.added, summary.corrected, summary.replayed), (0, 1, True))
        self.assertEqual(updated.processed_results, {"1": observed_at})
        self.assertEqual(updated.result_history["1"]["winner_team_id"], "12")
        self.assertLess(updated.ratings["11"][0], 1500)
        self.assert_matches_full_replay(updated)
        repeated, summary = reconcile_results(updated, [correction], observed_at + HOUR)
        self.assertIs(repeated, updated)
        self.assertEqual(summary.corrected, 0)

    def test_future_and_unobserved_results_do_not_modify_the_model(self):
        model = trained_state()
        matches = [
            finished_match(2, START, result_at=START + 2 * HOUR),
            finished_match(3, START + 2 * HOUR),
        ]
        updated, _ = reconcile_results(model, matches, START + HOUR)
        self.assertIs(updated, model)

    def test_explicit_cancellation_removes_the_result_and_keeps_source_identity(self):
        model = trained_state()
        match = {**match_payload(1, START - 3 * HOUR, 11, 12), "status": "CANCELLED"}
        updated, summary = reconcile_results(model, [match], START + HOUR)
        self.assertEqual(summary.withdrawn, 1)
        self.assertTrue(summary.replayed)
        self.assertEqual(updated.result_history, {})
        self.assertEqual(updated.ratings, {})
        self.assertEqual(updated.identity_matches, model.identity_matches)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model_state.json"
            save_model_state(updated, path)
            self.assertEqual(load_model_state(path), updated)

    def test_legacy_state_is_migrated_using_the_training_csv(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model_state.json"
            history = Path(directory) / "history.csv"
            write_history(history)
            original = build_model_state(read_events(history), ModelConfiguration(), START)
            save_model_state(replace(original, result_history=None), path)
            with patch.object(update, "verify_match_identity"), \
                    patch.object(update, "fetch_matches", return_value=[]), \
                    patch.object(update, "datetime", wraps=datetime) as clock:
                clock.now.return_value = START + HOUR
                with lock_model(path):
                    restored, _, _ = refresh_model(path, history, "http://pg.test")
            self.assertEqual(load_model_state(path), restored)
            self.assertEqual(restored, original)

    def test_failed_fetch_preserves_state_and_releases_lock(self):
        def interrupted_page():
            yield finished_match(2, START)
            raise OSError("zerwane połączenie")

        with TemporaryDirectory() as directory:
            path = Path(directory) / "model_state.json"
            save_model_state(trained_state(), path)
            before = path.read_bytes()
            with patch.object(update, "verify_match_identity"), patch.object(
                update, "fetch_matches", return_value=interrupted_page()
            ):
                with self.assertRaisesRegex(OSError, "zerwane połączenie"):
                    with lock_model(path):
                        with self.assertRaises(OSError):
                            with lock_model(path):
                                self.fail("Druga aktualizacja nie powinna uzyskać blokady")
                        refresh_model(path, path, "http://pg.test")
            self.assertEqual(path.read_bytes(), before)
            with lock_model(path):
                self.assertEqual(load_model_state(path), trained_state())


if __name__ == "__main__":
    unittest.main()
