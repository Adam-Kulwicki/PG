"""Sprawdza cykle agenta, restart i ponawianie po awarii."""

import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from ..runtime import agent, update
from ..core.model import ModelConfiguration, ModelState
from ..evaluation.monitor import summarize
from ..evaluation.replay import build_model_state, read_events
from .test_live import match_payload, write_history
from .test_update import HOUR, finished_match
from ..training.train import load_model_state, save_model_state
from ..runtime.update import UpdateSummary


class AgentTests(unittest.TestCase):
    def test_dry_run_restarts_from_saved_ratings_and_uses_current_results(self):
        now = datetime.now(timezone.utc)
        matches = [
            finished_match(4, now - 2 * HOUR, "HOME"),
            match_payload(5, now + 2 * HOUR, 11, 12),
            finished_match(6, now - HOUR, "AWAY", result_at=now + HOUR),
        ]
        with TemporaryDirectory() as directory:
            history = Path(directory) / "history.csv"
            state = Path(directory) / "model_state.json"
            db = Path(directory) / "monitor.sqlite3"
            write_history(history)
            save_model_state(build_model_state(read_events(history), ModelConfiguration(), now - HOUR), state)
            with patch.object(update, "verify_match_identity"), \
                    patch.object(update, "fetch_matches", return_value=matches), \
                    patch.object(agent, "print_report"), \
                    patch.object(agent, "publish_predictions") as publish:
                first, = agent.run_cycle("http://pg.test", state, history, monitor_path=db)
                persisted = load_model_state(state)
                state_bytes = state.read_bytes()
                second, = agent.run_cycle("http://pg.test", state, history, monitor_path=db)
                publish.assert_not_called()
                self.assertEqual(state.read_bytes(), state_bytes)

            self.assertEqual(set(persisted.processed_results), {"1", "2", "3", "4"})
            self.assertEqual(first.match_id, 5)
            self.assertEqual(first.probability_a, persisted.probability("11", "12", first.predicted_at))
            self.assertEqual(first.probability_a, second.probability_a)
            self.assertEqual(summarize(db, "http://pg.test"), {})

            final = finished_match(5, now + 2 * HOUR, "HOME")
            with patch.object(update, "verify_match_identity"), \
                    patch.object(update, "fetch_matches", return_value=[final]), \
                    patch.object(update, "datetime", wraps=datetime) as update_clock, \
                    patch.object(agent, "datetime", wraps=datetime) as forecast_clock, \
                    patch.object(agent, "print_report"):
                update_clock.now.return_value = now + 3 * HOUR
                forecast_clock.now.return_value = now + 4 * HOUR
                self.assertEqual(agent.run_cycle("http://pg.test", state, history, monitor_path=db), [])
            (metrics, _), = summarize(db, "http://pg.test").values()
            self.assertEqual(metrics.matches, 1)
            self.assertAlmostEqual(metrics.brier_score, (second.probability_a - 1) ** 2)

    def test_archives_forecasts_before_a_publication_failure(self):
        now = datetime.now(timezone.utc)
        model = ModelState(ModelConfiguration(), as_of=now - HOUR, result_history={})
        fixtures = [match_payload(9, now + HOUR)]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model_state.json"
            db = Path(directory) / "monitor.sqlite3"

            def failing_post(api_url, forecasts):
                with closing(sqlite3.connect(db)) as connection:
                    saved, = connection.execute("SELECT match_id FROM forecasts").fetchone()
                self.assertEqual(saved, forecasts[0].match_id)
                raise OSError("zerwane połączenie")

            with patch.object(agent, "refresh_model", return_value=(model, fixtures, UpdateSummary(0, 0, 0, False))), \
                    patch.object(agent, "print_report"), \
                    patch.object(agent, "publish_predictions", side_effect=failing_post):
                with self.assertRaisesRegex(OSError, "zerwane połączenie"):
                    agent.run_cycle("http://pg.test", path, path, monitor_path=db, publish=True)

    def test_loop_backs_off_and_resets_the_delay_after_a_successful_cycle(self):
        cycle = Mock(side_effect=[OSError("offline"), ValueError("niepełne dane"), None,
                                 OSError("offline"), KeyboardInterrupt()])
        with patch.object(agent, "sleep") as pause, self.assertLogs(agent.LOG, level="WARNING"):
            with self.assertRaises(KeyboardInterrupt):
                agent.run_loop(cycle, 60)
        self.assertEqual(pause.call_args_list, [call(5), call(10), call(60), call(5)])


if __name__ == "__main__":
    unittest.main()
