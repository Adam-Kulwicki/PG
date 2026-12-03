"""Liczy metryki eksperymentu CS2 i przygotowuje raport kalibracji."""

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter

from ..features import FeatureRow
from .report import CALIBRATION_BINS, CalibrationBin, ScoreAccumulator, add_calibration


MODEL_LABELS = {
    "elo": "Zoptymalizowane Elo",
    "logistic": "Regresja logistyczna",
    "random_forest": "Random Forest",
    "xgboost_elo": "XGBoost (Elo)",
    "xgboost_full": "XGBoost (pełne cechy)",
}


def evaluate_predictions(probabilities: Sequence[float], rows: list[FeatureRow]) -> dict:
    """Ocenia jedną prognozę na mecz, zawsze w orientacji ze zbioru cech."""
    if len(probabilities) != len(rows):
        raise ValueError("Liczba prawdopodobieństw musi odpowiadać liczbie meczów")
    scores = ScoreAccumulator()
    bins = [CalibrationBin() for _ in range(CALIBRATION_BINS)]
    for probability, row in zip(probabilities, rows):
        value = float(probability)
        if not 0 <= value <= 1:
            raise ValueError(f"Niepoprawne prawdopodobieństwo meczu {row.match_id}")
        scores.add(value, row.a_won)
        add_calibration(bins, value, row.a_won)
    return {
        **asdict(scores.metrics()),
        "calibration": [
            {
                "lower": index / CALIBRATION_BINS, "upper": (index + 1) / CALIBRATION_BINS,
                "matches": interval.matches, "mean_probability": interval.total_probability / interval.matches,
                "observed_win_rate": interval.wins / interval.matches,
            }
            for index, interval in enumerate(bins) if interval.matches
        ],
    }


def plot_calibration(path: Path, models: dict) -> None:
    """Rysuje kalibrację na teście z tymi samymi przedziałami dla każdego modelu."""
    figure = Figure(figsize=(8.6, 6), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots()
    axes.plot((0, 1), (0, 1), linestyle="--", color="0.55", label="Idealna kalibracja")
    for (name, model), marker in zip(models.items(), ("o", "s", "^", "D", "P")):
        bins = model["test"]["calibration"]
        axes.plot(
            [interval["mean_probability"] for interval in bins],
            [interval["observed_win_rate"] for interval in bins],
            marker=marker, markersize=5, linewidth=1.5, label=MODEL_LABELS[name],
        )
    axes.set(
        title=f"Kalibracja modeli CS2 na zbiorze testowym ({models['elo']['test']['matches']} meczów)",
        xlabel="Średnie prognozowane prawdopodobieństwo wygranej A",
        ylabel="Rzeczywisty odsetek zwycięstw A", xlim=(0, 1), ylim=(0, 1),
    )
    axes.xaxis.set_major_formatter(PercentFormatter(1))
    axes.yaxis.set_major_formatter(PercentFormatter(1))
    axes.grid(alpha=0.25)
    axes.legend(loc="upper left")
    figure.savefig(path, dpi=160)


def render_report(report: dict) -> str:
    """Zestawia wyniki, lukę między treningiem i walidacją oraz cechy XGBoost."""
    models = report["models"]
    chosen = report["selected_on_validation"]
    elo_test, chosen_test = models["elo"]["test"], models[chosen]["test"]
    overlap = report["previously_analyzed_test_matches"]
    lines = [
        "# Porównanie modeli CS2", "", "## Dane i okresy", "",
        f"Replay wykorzystał {report['history_matches']} meczów. Do zbioru cech weszło {report['feature_rows']}.",
        f"Na teście {overlap} z {elo_test['matches']} meczów leży w okresie analizowanym wcześniej. "
        "Porównanie tych meczów ma charakter retrospektywny.", "",
        "| Okres | Pierwszy start UTC | Ostatni start UTC | Mecze |", "| --- | --- | --- | ---: |",
    ]
    for period, label in (("training", "Trening"), ("validation", "Walidacja"), ("test", "Test")):
        info = report["periods"][period]
        lines.append(f"| {label} | {info['first_match_at']} | {info['last_match_at']} | {info['matches']} |")
    lines.extend([
        "", "Liczba meczów wykluczonych przez późną dostępność etykiety wynosi "
        f"{report['late_training_results']} w treningu i {report['late_validation_results']} w walidacji.", "",
        "## Wyniki na teście", "",
        "| Model | Accuracy | Brier | Log loss | Brier skill (względem 50/50) | Mecze |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for name, result in models.items():
        test = result["test"]
        lines.append(
            f"| {MODEL_LABELS[name]} | {test['accuracy']:.2%} | {test['brier_score']:.6f} | "
            f"{test['log_loss']:.6f} | {test['brier_skill_score']:+.2%} | {test['matches']} |"
        )
    elo_boost = models["xgboost_elo"]
    full_boost = models["xgboost_full"]
    validation_change = full_boost["validation"]["log_loss"] - elo_boost["validation"]["log_loss"]
    test_change = full_boost["test"]["log_loss"] - elo_boost["test"]["log_loss"]
    lines.extend([
        "", "## Trening i walidacja", "",
        "| Model | Brier trening | Brier walidacja | Log loss trening | Log loss walidacja | Różnica log loss |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for name, result in models.items():
        train, validation = result["training"], result["validation"]
        gap = validation["log_loss"] - train["log_loss"]
        lines.append(
            f"| {MODEL_LABELS[name]} | {train['brier_score']:.6f} | {validation['brier_score']:.6f} | "
            f"{train['log_loss']:.6f} | {validation['log_loss']:.6f} | {gap:+.6f} |"
        )
    largest_gap = max(models, key=lambda name: models[name]["validation"]["log_loss"] - models[name]["training"]["log_loss"])
    lines.extend([
        "", f"Największą różnicę log loss między treningiem a walidacją ma **{MODEL_LABELS[largest_gap]}**. "
        "Dodatnia różnica może wskazywać przeuczenie. Wpływ na nią mają też różnice między okresami.",
        "", "## Cechy wykorzystane przez XGBoost", "",
        "Ważność pokazuje udział średniego zysku z podziałów drzewa w wybranych rundach boostingu.", "",
    ])
    for name in ("xgboost_elo", "xgboost_full"):
        lines.extend([f"### {MODEL_LABELS[name]}", "", "| Cecha | Gain |", "| --- | ---: |"])
        for feature in models[name]["importance"][:10]:
            lines.append(f"| `{feature['name']}` | {feature['gain']:.4f} |")
        lines.append("")
    lines.extend([
        "## Kalibracja", "", "![Krzywe kalibracji modeli na teście](calibration.png)", "",
        "Każdy punkt odpowiada jednemu z dziesięciu przedziałów prawdopodobieństwa. "
        "Liczebności i średnie w poszczególnych przedziałach są w `report.json`.", "",
        "## Wnioski", "",
        f"Według log loss walidacji wybrano **{MODEL_LABELS[chosen]}**. "
        f"Na teście różnica względem Elo wyniosła {chosen_test['log_loss'] - elo_test['log_loss']:+.6f} log loss "
        f"oraz {chosen_test['brier_score'] - elo_test['brier_score']:+.6f} Brier.", "",
        f"Dodatkowe cechy zmieniły log loss XGBoost o {validation_change:+.6f} na walidacji "
        f"i o {test_change:+.6f} na teście względem wariantu Elo. "
        "Kolejny eksperyment warto ocenić na późniejszym okresie zaplanowanym przed obejrzeniem wyników.", "",
    ])
    return "\n".join(lines)
