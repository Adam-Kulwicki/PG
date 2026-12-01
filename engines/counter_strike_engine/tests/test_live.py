"""Testy treningu i prognoz dla terminarza CS2."""

import csv
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from ..runtime import predict
from ..core.elo import EloParameters
from ..core.model import ModelConfiguration, ModelState
from ..runtime.predict import fair_odds, predict_matches, verify_match_identity, write_predictions
from ..evaluation.replay import build_model_state, read_events, replay_events
from ..training.train import load_model_state, save_model_state, train


AS_OF = datetime(2026, 1, 3, 12, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
CONFIGURATION = ModelConfiguration(
    parameters=EloParameters(k_factor=16, score_margin_weight=0.5, form_elo_weight=40),
    half_life_days=90,
    score_margin=True,
    form_window=3,
)


def write_history(path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow((
            "match_id", "starts_at", "result_available_at", "team_a_id", "team_b_id",
            "winner_team_id", "maps_won_a", "maps_won_b",
        ))
        # Celowo podajemy mecze poza kolejnością chronologiczną.
        writer.writerows((
            (3, AS_OF.isoformat(), (AS_OF + HOUR).isoformat(), 11, 12, 12, 1, 2),
            (2, (AS_OF - HOUR).isoformat(), AS_OF.isoformat(), 11, 12, 12, 0, 2),
            (1, (AS_OF - 3 * HOUR).isoformat(), (AS_OF - 2 * HOUR).isoformat(), 11, 12, 11, 2, 0),
        ))


def match_payload(match_id: int, starts_at: datetime, home: int = 11, away: int = 13) -> dict:
    return {
        "id": match_id,
        "sport": "CS2",
        "status": "SCHEDULED",
        "match_date": starts_at.isoformat(),
        "home_participant_id": home,
        "away_participant_id": away,
        "home_name": f"Drużyna {home}",
        "away_name": f"Drużyna {away}",
    }


class TrainingTests(unittest.TestCase):
    def test_training_shares_replay_chronology_at_prediction_time(self):
        with TemporaryDirectory() as directory:
            history = Path(directory) / "history.csv"
            write_history(history)
            events = read_events(history)

        state = build_model_state(events, CONFIGURATION, AS_OF)
        predictions, _ = replay_events(
            events,
            CONFIGURATION.half_life_days,
            score_margin=True,
            form_window=CONFIGURATION.form_window,
            parameters=CONFIGURATION.parameters,
        )
        self.assertEqual(state.as_of, AS_OF)
        self.assertEqual(state.processed_results, {"1": AS_OF - 2 * HOUR})
        self.assertEqual(set(state.pending_expectations), {"2"})
        self.assertEqual(state.ratings["11"][1], AS_OF - 2 * HOUR)
        self.assertEqual(len(state.recent_form["11"]), 1)
        self.assertGreater(state.probability("11", "12", AS_OF), 0.5)
        self.assertEqual(state.probability("11", "12", AS_OF), predictions[-1].probability_a)
        with self.assertRaises(ValueError):
            state.probability("11", "12", AS_OF - HOUR)

    def test_training_from_best_parameters_saves_full_state(self):
        with TemporaryDirectory() as directory:
            history = Path(directory) / "history.csv"
            params = Path(directory) / "best_params.json"
            output = Path(directory) / "model_state.json"
            write_history(history)
            params.write_text(json.dumps({
                "parameters": {
                    "k_factor": 16, "initial_rating": 1500, "elo_scale": 400,
                    "score_margin_weight": 0.5, "half_life_days": 90,
                    "form_window": 3, "form_elo_weight": 40,
                },
            }), encoding="utf-8")

            train(history, params, output, AS_OF)
            restored = load_model_state(output)
            expected = build_model_state(read_events(history), CONFIGURATION, AS_OF)
            self.assertEqual(restored, expected)
            self.assertEqual(restored.identity_matches[0]["match_id"], "1")
            save_model_state(restored, output)
            self.assertEqual(load_model_state(output), restored)

            document = json.loads(output.read_text(encoding="utf-8"))
            document["ratings"]["11"]["updated_at"] = (AS_OF + HOUR).isoformat()
            output.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_model_state(output)


class PredictionTests(unittest.TestCase):
    def test_predictions_keep_the_pg_team_order_and_initial_rating_for_unknown_teams(self):
        model = ModelState(CONFIGURATION, ratings={"11": (1600, AS_OF - HOUR)}, as_of=AS_OF)
        matches = [
            match_payload(1, AS_OF - HOUR),
            match_payload(2, AS_OF),
            match_payload(3, AS_OF + HOUR, 13, 11),
            match_payload(4, AS_OF + 2 * HOUR, 13, 14),
            {**match_payload(5, AS_OF + 3 * HOUR), "status": "FINISHED"},
        ]
        predictions = predict_matches(model, matches, AS_OF)

        self.assertEqual([prediction.match_id for prediction in predictions], [3, 4])
        known, unknown = predictions
        self.assertEqual(known.predicted_at, AS_OF)
        self.assertEqual(known.team_a_id, "13")
        self.assertEqual(known.team_b_id, "11")
        self.assertEqual(known.team_b_name, "Drużyna 11")
        self.assertEqual(known.probability_a, model.probability("13", "11", AS_OF))
        self.assertLess(known.probability_a, 0.5)
        self.assertAlmostEqual(known.probability_a + known.probability_b, 1)
        self.assertAlmostEqual(known.fair_odds_b, 1 / known.probability_b)
        self.assertEqual((unknown.probability_a, unknown.probability_b), (0.5, 0.5))
        self.assertEqual((unknown.fair_odds_a, unknown.fair_odds_b), (2, 2))
        self.assertEqual(set(model.ratings), {"11"})

    def test_decimal_odds(self):
        self.assertAlmostEqual(fair_odds(0.8), 1.25)
        self.assertEqual(fair_odds(0.5), 2)
        self.assertEqual(fair_odds(1), 1)
        self.assertIsNone(fair_odds(0))

    def test_exports_include_match_identity_and_prediction_timestamp(self):
        model = ModelState(CONFIGURATION, as_of=AS_OF)
        predictions = predict_matches(model, [match_payload(1, AS_OF + HOUR)], AS_OF)
        with TemporaryDirectory() as directory:
            csv_path = Path(directory) / "predictions.csv"
            json_path = Path(directory) / "predictions.json"
            write_predictions(predictions, csv_path)
            write_predictions(predictions, json_path)
            with csv_path.open(encoding="utf-8", newline="") as stream:
                csv_record, = csv.DictReader(stream)
            json_record, = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(int(csv_record["match_id"]), json_record["match_id"])
            self.assertEqual(datetime.fromisoformat(csv_record["predicted_at"].replace("Z", "+00:00")), AS_OF)
            self.assertEqual(csv_record["predicted_at"], json_record["predicted_at"])
            self.assertEqual(float(csv_record["fair_odds_a"]), json_record["fair_odds_a"])

    def test_reused_match_id_is_rejected_even_with_same_participant_ids(self):
        starts_at = AS_OF - HOUR
        model = ModelState(CONFIGURATION, as_of=AS_OF, identity_matches=[{
            "match_id": "1", "starts_at": starts_at.isoformat(),
            "team_a_id": "11", "team_b_id": "13",
        }])
        anchor = {**match_payload(1, starts_at, 13, 11), "status": "FINISHED"}
        with patch.object(predict, "fetch_match", return_value=anchor) as fetch:
            verify_match_identity(model, "http://pg.test")
            fetch.assert_called_once_with("http://pg.test", 1)
            fetch.return_value = {**anchor, "sport": "TENNIS"}
            with self.assertRaises(ValueError):
                verify_match_identity(model, "http://pg.test")


class PublishTests(unittest.TestCase):
    def test_posts_probabilities_in_pg_order_and_skips_started_matches(self):
        generated_at = datetime.now(timezone.utc) - HOUR
        model = ModelState(CONFIGURATION, ratings={"11": (1600, generated_at)}, as_of=generated_at)
        expired, upcoming = predict_matches(model, [
            match_payload(1, generated_at + HOUR / 2),
            match_payload(2, generated_at + 2 * HOUR, home=13, away=11),
        ], generated_at)

        with patch.object(predict, "urlopen") as post:
            post.return_value.__enter__.return_value.status = 201
            self.assertEqual(predict.publish_predictions("http://pg.test/", [expired, upcoming]), (1, 1))

        post.assert_called_once()
        request = post.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, "http://pg.test/api/v1/predictions")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertLess(upcoming.probability_a, 0.5)
        self.assertEqual(json.loads(request.data), {
            "match_id": 2,
            "model_name": "Elo_CS2",
            "model_version": "1.0",
            "prob_home": upcoming.probability_a,
            "prob_draw": 0.0,
            "prob_away": upcoming.probability_b,
        })

    def test_reports_failed_match_and_previously_confirmed_posts(self):
        generated_at = datetime.now(timezone.utc)
        model = ModelState(CONFIGURATION, as_of=generated_at)
        predictions = predict_matches(model, [
            match_payload(1, generated_at + HOUR),
            match_payload(2, generated_at + HOUR),
            match_payload(3, generated_at + HOUR),
        ], generated_at)
        with patch.object(predict, "urlopen") as post:
            accepted = post.return_value
            accepted.__enter__.return_value.status = 201
            post.side_effect = [accepted, HTTPError("http://pg.test", 404, "Not Found", None, None)]
            with self.assertRaisesRegex(OSError, r"meczu 2.*wcześniej 1 prognoz.*404"):
                predict.publish_predictions("http://pg.test", predictions)
            self.assertEqual(post.call_count, 2)

    def test_cli_requires_explicit_publish_flag(self):
        now = datetime.now(timezone.utc)
        model = ModelState(CONFIGURATION, as_of=now - HOUR)
        fixtures = [match_payload(1, now + HOUR)]
        with patch.object(predict, "load_model_state", return_value=model), \
                patch.object(predict, "verify_match_identity"), \
                patch.object(predict, "fetch_matches", return_value=fixtures), \
                patch.object(predict, "publish_predictions", return_value=(1, 0)) as publish, \
                redirect_stdout(StringIO()):
            with patch("sys.argv", ["predict"]):
                predict.main()
            publish.assert_not_called()
            with patch("sys.argv", ["predict", "--publish"]):
                predict.main()
            publish.assert_called_once()
            self.assertEqual(publish.call_args.args[1][0].match_id, 1)


if __name__ == "__main__":
    unittest.main()
