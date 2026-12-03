"""Trenuje klasyfikatory CS2 i wybiera konfigurację na walidacji chronologicznej."""

from dataclasses import dataclass
from datetime import datetime

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier
from xgboost.callback import EarlyStopping

from ..core.ml import FittedClassifier, feature_matrices
from ..core.model import ModelConfiguration
from ..evaluation.report import ScoreAccumulator
from ..features import ELO_FEATURES, FEATURE_NAMES, FeatureRow


SEED = 42
BOOSTED_DEPTHS = ({"max_depth": 2}, {"max_depth": 3})
SETTINGS = {
    "logistic": ({"C": 0.03}, {"C": 0.3}, {"C": 1.0}),
    "random_forest": ({"max_depth": 4}, {"max_depth": 6}),
    "xgboost_elo": BOOSTED_DEPTHS,
    "xgboost_full": BOOSTED_DEPTHS,
}


@dataclass(frozen=True)
class TimeSplit:
    training: list[FeatureRow]
    validation: list[FeatureRow]
    test: list[FeatureRow]
    late_training_results: int
    late_validation_results: int


def split_by_time(rows: list[FeatureRow], validation_from: datetime, test_from: datetime) -> TimeSplit:
    """Dzieli po starcie i odrzuca z uczenia etykiety dostępne po jego granicy."""
    if validation_from.utcoffset() is None or test_from.utcoffset() is None or validation_from >= test_from:
        raise ValueError("Podaj rosnące granice walidacji i testu ze strefą czasową")
    training = [row for row in rows if row.starts_at < validation_from]
    validation = [row for row in rows if validation_from <= row.starts_at < test_from]
    test = [row for row in rows if row.starts_at >= test_from]
    ready_training = [row for row in training if row.result_available_at < validation_from]
    ready_validation = [row for row in validation if row.result_available_at < test_from]
    if not ready_training or not ready_validation or not test:
        raise ValueError("Trening, walidacja i test wymagają meczów z rozstrzygniętymi wynikami")
    return TimeSplit(
        ready_training, ready_validation, test, len(training) - len(ready_training),
        len(validation) - len(ready_validation),
    )


def _augmented(rows: list[FeatureRow], names: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    direct, mirror = feature_matrices([row.values for row in rows], names)
    labels = np.asarray([row.a_won for row in rows], dtype=int)
    # Każda strona meczu występuje jako A w jednym przykładzie treningowym.
    return np.concatenate((direct, mirror)), np.concatenate((labels, 1 - labels))


def fit_classifier(
    name: str,
    training: list[FeatureRow],
    validation: list[FeatureRow],
    configuration: ModelConfiguration,
    available_from: datetime,
) -> FittedClassifier:
    """Wybiera spośród małej siatki parametrów według log loss walidacji."""
    if not training or not validation:
        raise ValueError("Trening i walidacja wymagają co najmniej jednego meczu")
    if (
        available_from.utcoffset() is None
        or max(row.result_available_at for row in training) >= min(row.starts_at for row in validation)
        or max(row.result_available_at for row in validation) >= available_from
    ):
        raise ValueError("Etykiety treningowe i walidacyjne muszą być znane przed kolejnym okresem")
    names = ELO_FEATURES if name == "xgboost_elo" else FEATURE_NAMES
    boosted = name in ("xgboost_elo", "xgboost_full")
    train_x, train_y = _augmented(training, names)
    if boosted:
        validation_x, validation_y = _augmented(validation, names)
    validation_values = [row.values for row in validation]
    best = None
    best_score = (float("inf"), float("inf"))

    for candidate in SETTINGS[name]:
        if boosted:
            # Płytkie drzewa, małe kroki i regularyzacja ograniczają dopasowanie do szumu.
            settings = {
                "objective": "binary:logistic", "eval_metric": "logloss", "n_estimators": 300,
                "learning_rate": 0.035, "subsample": 0.85, "colsample_bytree": 0.85,
                "min_child_weight": 8, "reg_lambda": 4, "reg_alpha": 0.1,
                "tree_method": "hist", "device": "cpu", "random_state": SEED, "n_jobs": 1, **candidate,
            }
            # Zapisujemy drzewa z najlepszej rundy na walidacji. XGBoost sam obsługuje braki NaN.
            patience = 25
            estimator = XGBClassifier(**settings, callbacks=[EarlyStopping(rounds=patience, save_best=True)])
            estimator.fit(train_x, train_y, eval_set=[(validation_x, validation_y)], verbose=False)
            settings.update(early_stopping_rounds=patience, boosting_rounds=estimator.best_iteration + 1)
        else:
            # Mediany i skale liczymy tylko na próbie treningowej, także dla kolumn całkiem pustych.
            imputer = SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)
            if name == "logistic":
                settings = {"max_iter": 500, "random_state": SEED, **candidate}
                estimator = make_pipeline(imputer, StandardScaler(), LogisticRegression(**settings))
            else:
                settings = {
                    "n_estimators": 200, "min_samples_leaf": 12, "random_state": SEED, "n_jobs": 1, **candidate,
                }
                estimator = make_pipeline(imputer, RandomForestClassifier(**settings))
            estimator.fit(train_x, train_y)
        model = FittedClassifier(name, names, settings, configuration, available_from, estimator)
        scores = ScoreAccumulator()
        for probability, row in zip(model.predict_proba(validation_values), validation):
            scores.add(float(probability), row.a_won)
        metrics = scores.metrics()
        score = metrics.log_loss, metrics.brier_score
        if score < best_score:
            best, best_score = model, score
    assert best is not None
    return best
