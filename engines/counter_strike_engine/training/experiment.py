"""Porównuje zoptymalizowane Elo i modele ML na identycznych okresach CS2."""

import argparse
import csv
import json
from dataclasses import asdict
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TextIO

from xgboost import __version__ as xgboost_version

from ..core.ml import FittedClassifier, save_model
from ..core.model import write_atomic
from ..evaluation.ml_report import MODEL_LABELS, evaluate_predictions, plot_calibration, render_report
from ..features import ELO_FEATURES, FeatureRow, read_features
from .ml import SETTINGS, fit_classifier, split_by_time
from .optimize import PREVIOUS_ANALYSIS_FROM, PREVIOUS_ANALYSIS_THROUGH
from .train import _timestamp


def _importance(model: FittedClassifier) -> list[dict]:
    gains = model.estimator.feature_importances_
    return sorted(
        ({"name": name, "gain": float(gain)} for name, gain in zip(model.feature_names, gains)),
        key=lambda feature: feature["gain"], reverse=True,
    )


def _period(rows: list[FeatureRow]) -> dict:
    return {
        "first_match_at": min(row.starts_at for row in rows).isoformat(),
        "last_match_at": max(row.starts_at for row in rows).isoformat(), "matches": len(rows),
    }


def compare_models(features: Path, validation_from: datetime, test_from: datetime, output: Path) -> dict:
    """Przygotowuje artefakty treningu i jednorazową ocenę na okresie testowym."""
    start = perf_counter()
    if output.exists() and any(output.iterdir()):
        raise ValueError("Wybierz osobny katalog wynikowy, aby zachować wcześniejsze eksperymenty")
    dataset = read_features(features)
    split = split_by_time(dataset.rows, validation_from, test_from)
    periods = {"training": split.training, "validation": split.validation, "test": split.test}
    models: dict[str, dict] = {"elo": {"features": ELO_FEATURES, "settings": asdict(dataset.configuration)}}
    fitted = {}
    for name in SETTINGS:
        print(f"Trening i walidacja {MODEL_LABELS[name]}", flush=True)
        model = fit_classifier(name, split.training, split.validation, dataset.configuration, test_from)
        fitted[name] = model
        models[name] = {"features": model.feature_names, "settings": model.settings}
        if name.startswith("xgboost_"):
            models[name]["importance"] = _importance(model)

    # Wszystkie konfiguracje wybieramy przed pierwszym odczytem metryk testowych.
    for period in ("training", "validation"):
        rows = periods[period]
        values = [row.values for row in rows]
        models["elo"][period] = evaluate_predictions([row["elo_probability_a"] for row in values], rows)
        for name, model in fitted.items():
            models[name][period] = evaluate_predictions(model.predict_proba(values), rows)
    selected = min(models, key=lambda name: (models[name]["validation"]["log_loss"], models[name]["validation"]["brier_score"]))

    test_values = [row.values for row in split.test]
    predictions = {"elo": [row["elo_probability_a"] for row in test_values]}
    predictions.update({name: model.predict_proba(test_values) for name, model in fitted.items()})
    for name, probabilities in predictions.items():
        models[name]["test"] = evaluate_predictions(probabilities, split.test)

    report = {
        "history_matches": dataset.history_matches, "feature_rows": len(dataset.rows),
        "validation_from": validation_from.isoformat(), "test_from": test_from.isoformat(),
        "elo_parameters_available_from": dataset.first_eligible_at.isoformat() if dataset.first_eligible_at else None,
        "periods": {name: _period(rows) for name, rows in periods.items()},
        "late_training_results": split.late_training_results, "late_validation_results": split.late_validation_results,
        "previously_analyzed_test_matches": sum(
            PREVIOUS_ANALYSIS_FROM <= row.starts_at <= PREVIOUS_ANALYSIS_THROUGH for row in split.test
        ),
        "selected_on_validation": selected, "models": models,
        "versions": {"xgboost": xgboost_version, **{
            name: version(name) for name in ("numpy", "scikit-learn", "matplotlib")
        }},
        "duration_seconds": perf_counter() - start,
    }
    def write_predictions(stream: TextIO) -> None:
        writer = csv.writer(stream)
        writer.writerow(("match_id", "starts_at", "team_a_id", "team_b_id", "a_won", *predictions))
        for index, row in enumerate(split.test):
            writer.writerow((
                row.match_id, row.starts_at.isoformat(), row.team_a_id, row.team_b_id, int(row.a_won),
                *(values[index] for values in predictions.values()),
            ))

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as directory:
        # Publikujemy raport razem z wykresem i modelami dopiero po zapisaniu kompletu plików.
        artifacts = Path(directory) / "results"
        for name, model in fitted.items():
            save_model(artifacts / "models" / f"{name}.pkl", model)
        write_atomic(artifacts / "test_predictions.csv", write_predictions)
        write_atomic(artifacts / "report.json", lambda stream: json.dump(report, stream, indent=2, allow_nan=False))
        write_atomic(artifacts / "report.md", lambda stream: stream.write(render_report(report)))
        plot_calibration(artifacts / "calibration.png", models)
        artifacts.replace(output)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("features_csv", type=Path)
    parser.add_argument("--validation-from", required=True, type=_timestamp)
    parser.add_argument("--test-from", required=True, type=_timestamp)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = compare_models(args.features_csv, args.validation_from, args.test_from, args.output_dir)
    except (OSError, ValueError, csv.Error, KeyError) as error:
        parser.error(str(error))
    for name, result in report["models"].items():
        test = result["test"]
        print(f"{MODEL_LABELS[name]} | test {test['matches']} | Brier {test['brier_score']:.6f} | log loss {test['log_loss']:.6f}")
    print(f"Zapisano raport i modele w {args.output_dir}")


if __name__ == "__main__":
    main()
