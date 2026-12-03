"""Weryfikuje cechy przedmeczowe na małych historiach z kontrolowanym zegarem."""

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from ..core.model import ModelConfiguration
from ..evaluation.replay import match_events, replay_events, sort_events
from ..features import FEATURE_NAMES, build_feature_dataset, read_features, swapped_values, write_features


def at(hour):
    return datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=hour)


def match(match_id, start, end, winner="a", *, team_a="a", team_b="b", score=("", "")):
    return {
        "match_id": match_id, "starts_at": at(start).isoformat(), "result_available_at": at(end).isoformat(),
        "team_a_id": team_a, "team_b_id": team_b, "winner_team_id": winner,
        "maps_won_a": score[0], "maps_won_b": score[1],
    }


def events(*matches):
    return sort_events([event for game in matches for event in match_events(game)])


class FeatureTests(unittest.TestCase):
    def test_only_results_strictly_before_prediction_are_used(self):
        first = match("first", 0, 3, score=("2", "1"))
        tied = match("tied", 3, 5)
        target = match("target", 4, 8, score=("2", "0"))
        future = match("future", 6, 10)
        config = ModelConfiguration(score_margin=True)
        data = build_feature_dataset(events(first, tied, target, future), config)
        self.assertEqual(data.rows[1].values["a_matches"], 0)
        forecast = data.rows[2]
        self.assertEqual(forecast.values["a_matches"], 1)
        self.assertEqual(forecast.values["a_win_rate_last_5"], 1)
        self.assertAlmostEqual(forecast.values["a_map_win_rate"], 2 / 3)
        self.assertEqual(forecast.values["b_mean_map_margin"], -1)

        revised = build_feature_dataset(events(
            first, tied, match("target", 4, 8, "b", score=("0", "2")), match("future", 6, 10, "b"),
        ), config)
        self.assertNotEqual(forecast.a_won, revised.rows[2].a_won)
        self.assertEqual(forecast.values, revised.rows[2].values)

    def test_late_result_preserves_play_order_for_windows_and_h2h(self):
        data = build_feature_dataset(events(
            match("late", 0, 60, score=("2", "0")),
            match("newer", 20, 22, "b", score=("1", "2")),
            match("target", 61, 63),
        ), ModelConfiguration())
        values = data.rows[-1].values
        self.assertEqual(values["a_matches_last_7d"], 2)
        self.assertEqual(values["a_wins"], 1)
        self.assertEqual(values["a_losses"], 1)
        self.assertEqual(values["a_streak"], -1)
        self.assertEqual(values["a_win_rate_last_20"], 0.5)
        self.assertAlmostEqual(values["a_days_since_match"], 41 / 24)
        self.assertEqual(values["a_residual_mean_last_20"], 0)
        self.assertEqual(values["a_clean_sweep_rate"], 0.5)
        self.assertEqual(values["h2h_matches"], 2)
        self.assertEqual(values["h2h_last_1_a"], 0)
        self.assertEqual(values["h2h_last_2_a"], 1)
        self.assertIsNone(values["h2h_last_3_a"])

    def test_new_team_and_partial_map_score(self):
        data = build_feature_dataset(events(
            match("no_score", 0, 2, score=("2", "")),
            match("new_team", 3, 5, team_b="new"),
        ), ModelConfiguration(score_margin=True))
        values = data.rows[-1].values
        self.assertEqual(set(values), set(FEATURE_NAMES))
        self.assertEqual(values["a_map_results"], 0)
        self.assertIsNone(values["a_map_win_rate"])
        self.assertEqual(values["b_elo_rating"], 1500)
        self.assertEqual(values["b_matches"], 0)
        self.assertIsNone(values["b_days_since_match"])
        self.assertIsNone(values["b_win_rate_last_5"])

    def test_elo_parity_and_training_examples_begin_after_configuration_is_known(self):
        chronology = events(
            match("warmup", 0, 2, score=("2", "0")),
            match("first", 4, 6, "b", score=("1", "2")),
            match("second", 10, 12, score=("2", "1")),
        )
        config = ModelConfiguration(half_life_days=90, score_margin=True, form_window=3)
        expected, _ = replay_events(
            chronology, config.half_life_days, score_margin=config.score_margin, form_window=config.form_window,
            parameters=config.parameters, prediction_from=at(4),
        )
        dataset = build_feature_dataset(chronology, config, at(4))
        self.assertEqual(dataset.history_matches, 3)
        self.assertEqual([row.match_id for row in dataset.rows], [prediction.match_id for prediction in expected])
        self.assertEqual([row.values["elo_probability_a"] for row in dataset.rows], [p.probability_a for p in expected])
        self.assertEqual(dataset.rows[0].values["a_matches"], 1)

    def test_feature_mirror_and_csv_round_trip(self):
        dataset = build_feature_dataset(events(
            match("first", 0, 2, score=("2", "0")),
            match("end", 4, 6),
        ), ModelConfiguration())
        values = dataset.rows[-1].values
        swapped = swapped_values(values)
        self.assertEqual(swapped["a_elo_rating"], values["b_elo_rating"])
        self.assertEqual(swapped["elo_rating_diff"], -values["elo_rating_diff"])
        self.assertEqual(swapped["h2h_last_1_a"], 0)
        self.assertIsNone(swapped["h2h_last_2_a"])
        for key, value in swapped_values(swapped).items():
            if value is None:
                self.assertIsNone(values[key])
            else:
                self.assertAlmostEqual(value, values[key])

        with TemporaryDirectory() as directory:
            path = Path(directory) / "features.csv"
            write_features(path, dataset)
            self.assertEqual(read_features(path), dataset)
