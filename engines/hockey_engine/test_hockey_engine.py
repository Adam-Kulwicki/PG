"""Testy silnika (biblioteka standardowa, bez pytest).

Uruchomienie z katalogu engines/:
    python -m unittest hockey_engine.test_hockey_engine -v
"""

import json
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .elo import (
    INITIAL_RATING,
    regress_to_mean,
    three_way_probabilities,
    two_way_probabilities,
    update_ratings,
)
from .predict import build_predictions, current_state, read_upcoming, team_rating
from .predictions_client import build_payload, send_prediction
from .replay import Match, read_matches, replay_matches
from .report import scores, winner_accuracy


SAMPLE = Path(__file__).with_name("sample_history.csv")
SAMPLE_UPCOMING = Path(__file__).with_name("sample_upcoming.csv")


class EloTests(unittest.TestCase):
    def test_probabilities_sum_to_one(self):
        for home, away in ((1500, 1500), (1700, 1400), (1300, 1650)):
            self.assertAlmostEqual(sum(three_way_probabilities(home, away)), 1.0)
            self.assertAlmostEqual(sum(two_way_probabilities(home, away)), 1.0)

    def test_home_team_has_edge_when_equal(self):
        prob_home, _, prob_away = three_way_probabilities(1500, 1500)
        self.assertGreater(prob_home, prob_away)

    def test_draw_is_highest_for_equal_teams(self):
        _, draw_equal, _ = three_way_probabilities(1500, 1500)
        _, draw_mismatch, _ = three_way_probabilities(1800, 1300)
        self.assertGreater(draw_equal, draw_mismatch)

    def test_winner_gains_loser_loses(self):
        home, away = update_ratings(1500, 1500, 4, 1, "REG")
        self.assertGreater(home, 1500)
        self.assertLess(away, 1500)
        self.assertAlmostEqual(home + away, 3000)  # punkty tylko przechodzą

    def test_ot_win_gives_smaller_change_than_reg_win(self):
        reg_home, _ = update_ratings(1500, 1500, 3, 2, "REG")
        ot_home, _ = update_ratings(1500, 1500, 3, 2, "OT")
        self.assertGreater(reg_home, ot_home)

    def test_bigger_margin_gives_bigger_change(self):
        small, _ = update_ratings(1500, 1500, 2, 1, "REG")
        big, _ = update_ratings(1500, 1500, 6, 1, "REG")
        self.assertGreater(big, small)

    def test_invalid_results_raise(self):
        with self.assertRaises(ValueError):
            update_ratings(1500, 1500, 2, 2, "REG")
        with self.assertRaises(ValueError):
            update_ratings(1500, 1500, 4, 2, "OT")
        with self.assertRaises(ValueError):
            update_ratings(1500, 1500, 3, 2, "XYZ")

    def test_regression_to_mean(self):
        self.assertLess(regress_to_mean(1600), 1600)
        self.assertGreater(regress_to_mean(1600), INITIAL_RATING)


class ReplayTests(unittest.TestCase):
    def _match(self, match_id, day, home, away, hg, ag, end="REG", season="20242025"):
        return Match(match_id, datetime(2024, 10, day, tzinfo=timezone.utc), season,
                     home, away, hg, ag, end)

    def test_prediction_uses_only_past_results(self):
        matches = [
            self._match("1", 1, "A", "B", 5, 0),
            self._match("2", 2, "A", "B", 0, 5),
        ]
        predictions, _ = replay_matches(matches)
        # Pierwszy mecz: obie drużyny po 1500, wynik meczu 1 nie może wpływać na jego prognozę.
        first = predictions[0]
        expected = three_way_probabilities(1500, 1500)
        self.assertAlmostEqual(first.prob_home, expected[0])
        # Drugi mecz: A wygrała wcześniej, więc ma większe szanse niż w pierwszym.
        self.assertGreater(predictions[1].prob_home, first.prob_home)

    def test_outcome_mapping(self):
        self.assertEqual(self._match("1", 1, "A", "B", 3, 2, "OT").outcome("1x2"), "D")
        self.assertEqual(self._match("1", 1, "A", "B", 3, 2, "OT").outcome("12"), "H")
        self.assertEqual(self._match("1", 1, "A", "B", 1, 4).outcome("1x2"), "A")

    def test_sample_file_loads_and_elo_beats_uniform(self):
        matches = read_matches(SAMPLE)
        predictions, ratings = replay_matches(matches)
        self.assertEqual(len(predictions), len(matches))
        test = predictions[len(predictions) // 2:]
        outcomes = [p.match.outcome("1x2") for p in test]
        elo_brier, _ = scores([(p.prob_home, p.prob_draw, p.prob_away) for p in test], outcomes)
        uniform_brier, _ = scores([(1 / 3, 1 / 3, 1 / 3)] * len(test), outcomes)
        self.assertLess(elo_brier, uniform_brier)


class AccuracyTests(unittest.TestCase):
    def test_counts_favourite_hits(self):
        probs = [(0.7, 0.0, 0.3), (0.4, 0.0, 0.6), (0.6, 0.0, 0.4), (0.5, 0.0, 0.5)]
        home_won = [True, False, False, True]
        # trafione, trafione, pudło, pół trafienia przy równych szansach
        self.assertAlmostEqual(winner_accuracy(probs, home_won), 2.5 / 4)

    def test_draw_probability_is_ignored(self):
        # Na rynku 1X2 remis może być największy, a liczy się tylko gospodarz vs gość.
        self.assertEqual(winner_accuracy([(0.35, 0.36, 0.29)], [True]), 1.0)


class PayloadTests(unittest.TestCase):
    def test_valid_payload(self):
        payload = build_payload(4, 0.45, 0.22, 0.33)
        self.assertEqual(payload["match_id"], 4)
        self.assertEqual(payload["model_name"], "hockey_elo")

    def test_invalid_payload(self):
        with self.assertRaises(ValueError):
            build_payload(4, 0.6, 0.3, 0.3)


class PredictTests(unittest.TestCase):
    def setUp(self):
        self.history = read_matches(SAMPLE)
        self.upcoming = read_upcoming(SAMPLE_UPCOMING)

    def test_payloads_are_valid_for_backend(self):
        payloads = build_predictions(self.history, self.upcoming, market="12")
        self.assertEqual(len(payloads), len(self.upcoming))
        for payload in payloads:
            self.assertIsInstance(payload["match_id"], int)
            self.assertEqual(payload["prob_draw"], 0.0)
            total = payload["prob_home"] + payload["prob_draw"] + payload["prob_away"]
            self.assertAlmostEqual(total, 1.0, delta=0.01)

    def test_stronger_team_is_favourite(self):
        payloads = build_predictions(self.history, self.upcoming, market="12")
        # lodowe-wilki (najlepsza) vs szybkie-foki (najsłabsza) na własnym lodowisku
        self.assertGreater(payloads[0]["prob_home"], 0.6)

    def test_id_map_skips_unknown_matches(self):
        id_map = {"2025020901": 101}
        payloads = build_predictions(self.history, self.upcoming, id_map=id_map)
        self.assertEqual([p["match_id"] for p in payloads], [101])

    def test_new_season_regresses_ratings(self):
        ratings, last_season = current_state(self.history)
        same = team_rating("lodowe-wilki", "20252026", ratings, last_season)
        new = team_rating("lodowe-wilki", "20262027", ratings, last_season)
        self.assertLess(new, same)

    def test_send_prediction_posts_json(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                received.append((self.path, json.loads(body)))
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok": true}')

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.handle_request)
        thread.start()
        try:
            payload = build_payload(7, 0.55, 0.0, 0.45)
            send_prediction(f"http://127.0.0.1:{server.server_port}", payload)
        finally:
            thread.join(timeout=5)
            server.server_close()
        self.assertEqual(received[0][0], "/api/v1/predictions")
        self.assertEqual(received[0][1]["match_id"], 7)


if __name__ == "__main__":
    unittest.main()
