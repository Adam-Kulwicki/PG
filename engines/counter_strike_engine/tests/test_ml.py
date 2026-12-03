"""Sprawdza eksperyment ML wraz z artefaktami i interfejsem prognozy."""

import csv
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from ..core.model import ModelConfiguration
from ..features import ELO_FEATURES, FEATURE_NAMES, build_feature_dataset, swapped_values, write_features
from ..runtime.predict import predict_matches
from .test_features import at, events, match


ML_INSTALLED = all(find_spec(name) is not None for name in ("numpy", "sklearn", "xgboost", "matplotlib"))


@unittest.skipUnless(ML_INSTALLED, "Testy wymagają zależności z requirements-ml.txt")
class MLTests(unittest.TestCase):
    def test_split_excludes_results_available_exactly_at_next_period(self):
        from ..training.ml import split_by_time

        data = build_feature_dataset(events(
            match("training", 0, 2), match("training_delayed", 4, 6),
            match("validation", 6, 8), match("validation_delayed", 10, 12), match("test", 12, 14),
        ), ModelConfiguration())
        split = split_by_time(data.rows, at(6), at(12))
        self.assertEqual([row.match_id for row in split.training], ["training"])
        self.assertEqual([row.match_id for row in split.validation], ["validation"])
        self.assertEqual([row.match_id for row in split.test], ["test"])
        self.assertEqual((split.late_training_results, split.late_validation_results), (1, 1))

    def test_models_round_trip_symmetry_and_evaluation_on_same_matches(self):
        from ..core.ml import load_model
        from ..training.experiment import compare_models

        chronology = events(*(
            match(
                f"m{index}", index * 3, index * 3 + 2, "2" if index % 3 == 0 else "1",
                team_a="1", team_b="2",
                score=("", "") if index % 3 == 0 else ("2", str(index % 2)),
            )
            for index in range(24)
        ))
        data = build_feature_dataset(chronology, ModelConfiguration())
        with TemporaryDirectory() as directory:
            root = Path(directory)
            features = root / "features.csv"
            output = root / "experiment"
            write_features(features, data)
            report = compare_models(features, at(39), at(57), output)
            with (output / "test_predictions.csv").open(newline="") as stream:
                scored = list(csv.DictReader(stream))
            test = [row for row in data.rows if row.starts_at >= at(57)]
            self.assertEqual([row["match_id"] for row in scored], [row.match_id for row in test])
            values = [row.values for row in test]
            mirrored = [swapped_values(row) for row in values]
            for name, result in report["models"].items():
                with self.subTest(model=name):
                    self.assertEqual(result["test"]["matches"], len(test))
                    self.assertEqual(sum(interval["matches"] for interval in result["test"]["calibration"]), len(test))
                    if name == "elo":
                        self.assertEqual([float(row[name]) for row in scored], [row["elo_probability_a"] for row in values])
                        continue
                    loaded = load_model(output / "models" / f"{name}.pkl")
                    self.assertEqual(loaded.feature_names, ELO_FEATURES if name == "xgboost_elo" else FEATURE_NAMES)
                    self.assertEqual(loaded.settings, result["settings"])
                    probabilities = loaded.predict_proba(values)
                    self.assertEqual(probabilities.tolist(), [float(row[name]) for row in scored])
                    for direct, reverse in zip(probabilities, loaded.predict_proba(mirrored)):
                        self.assertTrue(0 <= direct <= 1)
                        self.assertAlmostEqual(direct + reverse, 1.0, places=12)
                    if name.startswith("xgboost_"):
                        self.assertGreater(loaded.settings["boosting_rounds"], 0)
                        self.assertLessEqual(loaded.settings["boosting_rounds"], loaded.settings["n_estimators"])
            self.assertTrue((output / "calibration.png").stat().st_size > 0)
            self.assertTrue((output / "report.md").is_file())

            loaded = load_model(output / "models" / "logistic.pkl")
            with self.assertRaises(ValueError):
                loaded.for_history(chronology, at(56))
            model = loaded.for_history(chronology, at(57))
            self.assertEqual(model.history.elo.processed_results.keys(), {row.match_id for row in data.rows[:19]})
            [prediction] = predict_matches(model, [{
                "id": 1234, "sport": "CS2", "status": "SCHEDULED", "match_date": at(62).isoformat(),
                "home_participant_id": 1, "away_participant_id": 99, "home_name": "A", "away_name": "B",
            }], at(57))
            self.assertTrue(0 <= prediction.probability_a <= 1)
            self.assertAlmostEqual(prediction.probability_a + model.probability("99", "1", at(57)), 1.0)
