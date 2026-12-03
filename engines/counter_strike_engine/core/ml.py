"""Przechowuje wytrenowane klasyfikatory i ujednolica prognozy obu stron meczu."""

import pickle
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Optional

import numpy as np

from ..evaluation.replay import MatchEvent
from ..features import (
    FEATURE_NAMES, FEATURE_VERSION, FeatureHistory, FeatureValues, configuration_from_metadata,
    replay_features, swapped_values,
)
from ..training.train import _timestamp
from .model import ModelConfiguration


ARTIFACT_VERSION = 1


def feature_matrices(
    values: Sequence[FeatureValues], names: tuple[str, ...]
) -> tuple[np.ndarray, np.ndarray]:
    """Utrzymuje kolejność kolumn i oznacza brakujące wartości przez NaN."""
    original = np.asarray([[row[name] for name in names] for row in values], dtype=float)
    swapped = np.asarray([[row[name] for name in names] for row in map(swapped_values, values)], dtype=float)
    return original, swapped


@dataclass(frozen=True)
class FittedClassifier:
    name: str
    feature_names: tuple[str, ...]
    settings: dict
    elo_configuration: ModelConfiguration
    available_from: datetime
    estimator: Any

    def predict_proba(self, values: Sequence[FeatureValues]) -> np.ndarray:
        """Zwraca szansę na wygraną pierwszej drużyny w każdym meczu."""
        if not values:
            return np.empty(0, dtype=float)
        original, swapped = feature_matrices(values, self.feature_names)
        raw = np.asarray(self.estimator.predict_proba(np.concatenate((original, swapped))), dtype=float)[:, 1]
        # Klasyfikator może dać niespójne odpowiedzi dla obu kolejności. Uśredniamy z dopełnieniem.
        size = len(values)
        return (raw[:size] + (1 - raw[size:])) / 2

    def for_history(self, events: list[MatchEvent], as_of: datetime) -> "HistoryClassifier":
        """Wiąże model ze stanem cech przygotowanym raz na bieżącą prognozę."""
        if as_of.utcoffset() is None or as_of < self.available_from:
            raise ValueError("Czas predykcji musi zawierać strefę i przypadać po wyborze modelu")
        return HistoryClassifier(self, replay_features(events, self.elo_configuration, as_of=as_of))


@dataclass(frozen=True)
class HistoryClassifier:
    """Udostępnia klasyfikator przez ten sam interfejs co stan Elo."""

    classifier: FittedClassifier
    history: FeatureHistory

    @property
    def as_of(self) -> Optional[datetime]:
        return self.history.elo.as_of

    def probability(self, team_a: str, team_b: str, at: datetime) -> float:
        # Stały porządek eliminuje także drobne różnice przy ponownym liczeniu cech pary.
        first, second = sorted((team_a, team_b))
        probability = float(self.classifier.predict_proba([self.history.values(first, second, at)])[0])
        return probability if team_a == first else 1 - probability


def save_model(path: Path, model: FittedClassifier) -> None:
    """Zapisuje estymator i ustawienia w jednym lokalnym artefakcie."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as stream:
            temporary_path = Path(stream.name)
            # Słownik uniezależnia od tego, czy moduł uruchomiono z katalogu PG, czy engines.
            pickle.dump({
                "version": ARTIFACT_VERSION, "features_version": FEATURE_VERSION, "name": model.name,
                "feature_names": model.feature_names, "settings": model.settings,
                "elo_configuration": asdict(model.elo_configuration),
                "available_from": model.available_from.isoformat(), "estimator": model.estimator,
            }, stream, protocol=pickle.HIGHEST_PROTOCOL)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def load_model(path: Path) -> FittedClassifier:
    """Odczytuje model z własnego eksperymentu w zgodnym środowisku Pythona."""
    with path.open("rb") as stream:
        artifact = pickle.load(stream)
    if artifact["version"] != ARTIFACT_VERSION or artifact["features_version"] != FEATURE_VERSION:
        raise ValueError("Nieobsługiwana wersja zapisanego modelu lub cech")
    names = tuple(artifact["feature_names"])
    if not names or len(set(names)) != len(names) or not set(names).issubset(FEATURE_NAMES):
        raise ValueError("Zapisany model wymaga nieznanych lub powtórzonych cech")
    return FittedClassifier(
        artifact["name"], names, artifact["settings"], configuration_from_metadata(artifact["elo_configuration"]),
        _timestamp(artifact["available_from"]), artifact["estimator"],
    )
