import pandas as pd
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from xgboost import XGBClassifier
from sklearn.model_selection import TimeSeriesSplit
import json
from pathlib import Path
import joblib
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from prepare_data import fetch_nba_info_from_server, prepare_training_data


# Funkcja do optymalizacji hiperparametrów za pomocą Optuny
def tune_hyperparameters(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    n_trials: int = 50,
) -> dict:
    import optuna

    # Mute logów optuny bo bardzo długie (poza warningami i błędami)
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    # TimeSeriesSplit gwarantuje że przy cross validacji trenujemy na starszych meczach
    tscv = TimeSeriesSplit(n_splits=5)

    def objective(trial: optuna.Trial) -> float:
        params = {
            "n_estimators": trial.suggest_int("n_estimators", 100, 600),
            "max_depth": trial.suggest_int("max_depth", 2, 5),
            "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.1, log=True),
            "subsample": trial.suggest_float("subsample", 0.6, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.5, 1.0),
            "min_child_weight": trial.suggest_int("min_child_weight", 1, 20),
            "reg_alpha": trial.suggest_float("reg_alpha", 1e-3, 10.0, log=True),
            "reg_lambda": trial.suggest_float("reg_lambda", 1e-3, 10.0, log=True),
            "eval_metric": "logloss",
            "random_state": 42,
        }

        scores = []
        for tr_idx, val_idx in tscv.split(X_train):
            model = XGBClassifier(**params)
            model.fit(
                X_train.iloc[tr_idx],
                y_train.iloc[tr_idx],
                verbose=False,
            )
            probs = model.predict_proba(X_train.iloc[val_idx])[:, 1]
            scores.append(log_loss(y_train.iloc[val_idx], probs))

        return float(sum(scores) / len(scores))

    study = optuna.create_study(direction="minimize")
    study.optimize(objective, n_trials=n_trials, show_progress_bar=True)
    return study.best_params


def train_model(
    games: pd.DataFrame,
    feature_cols: list[str],
    current_elo: dict[str, float] | None = None,
    model_dir: str = "models",
    tune: bool = True,
    processed_server_match_ids: list[int] | None = None,
) -> tuple[CalibratedClassifierCV, dict]:
    # Podział chronologiczny bez losowania, żeby uniknąć data leakage
    # (68% trening, 12% kalibracja prawdopodobieństw, 20% test)
    # Przy czym 12% kalibracyjne musi być inne niż dane testowe, bo inaczej kalibrator
    # byłby przeuczony
    n_total = len(games)
    train_end = int(n_total * 0.68)
    cal_end = int(n_total * 0.80)

    train_df = games.iloc[:train_end]
    cal_df = games.iloc[train_end:cal_end]
    test_df = games.iloc[cal_end:]

    X_train, y_train = train_df[feature_cols], train_df["TARGET_HOME_WIN"]
    X_cal, y_cal = cal_df[feature_cols], cal_df["TARGET_HOME_WIN"]
    X_test, y_test = test_df[feature_cols], test_df["TARGET_HOME_WIN"]

    # Jeżeli chcemy optymalizacje to ustawiamy tune na true
    # w przeciwnym przypadku działamy na "baseline" czyli w miarę domyślnych
    # parametrach
    if tune:
        best_params = tune_hyperparameters(X_train, y_train, n_trials=50)
        base_model = XGBClassifier(
            **best_params, eval_metric="logloss", random_state=42
        )
    else:
        base_model = XGBClassifier(
            n_estimators=200,
            max_depth=3,
            learning_rate=0.03,
            subsample=0.8,
            colsample_bytree=0.8,
            eval_metric="logloss",
            random_state=42,
        )
    # Finalny trening na zbiorze
    base_model.fit(X_train, y_train, verbose=False)

    # Kalibracja prawdopodobieństw na osobnym zbiorze walidacyjnym (metodą sigmoid)
    calibrated_model = CalibratedClassifierCV(
        estimator=FrozenEstimator(base_model),
        method="sigmoid",
    )
    calibrated_model.fit(X_cal, y_cal)

    # Model baseline wygrywa gospodarz z prawdopodobieństwem wziętym ze zbioru
    # treningowego
    home_win_rate = float(y_train.mean())
    dummy_probs = [home_win_rate] * len(y_test)
    dummy_preds = [1] * len(y_test)

    # Ewaluacja na najnowszych 20% meczów - tych których model jeszcze nie widział
    raw_probs = base_model.predict_proba(X_test)[:, 1]
    cal_probs = calibrated_model.predict_proba(X_test)[:, 1]
    preds = (cal_probs >= 0.5).astype(int)

    # Metryki:
    # - accuracy: jaki % zwycięzców model wytypował poprawnie
    # - log_loss: unikanie sytuacji w której drużyna ma 90% na wygranie a przegrywa (mocne kary)
    # - brier_score: średni błąd kwadratowy
    # - dummy_accuracy: skuteczność baseline'u - to trzeba pobić
    metrics = {
        "train_games": len(train_df),
        "cal_games": len(cal_df),
        "test_games": len(test_df),
        "dummy_accuracy": round(float(accuracy_score(y_test, dummy_preds)), 4),
        "dummy_log_loss": round(float(log_loss(y_test, dummy_probs)), 4),
        "accuracy": round(float(accuracy_score(y_test, preds)), 4),
        "raw_log_loss": round(float(log_loss(y_test, raw_probs)), 4),
        "calibrated_log_loss": round(float(log_loss(y_test, cal_probs)), 4),
        "brier_score": round(float(brier_score_loss(y_test, cal_probs)), 4),
    }

    # Zapiujemy skalibrowany model za pomocą joblib'a
    out_dir = Path(model_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(calibrated_model, out_dir / "calibrated_model.joblib")
    (out_dir / "feature_cols.json").write_text(
        json.dumps(feature_cols), encoding="utf-8"
    )

    # tutaj znowu zmieniamy na odpowiedni dla Rusta typ daty
    if current_elo is not None:
        last_game_date = pd.to_datetime(games["GAME_DATE"].max()).tz_localize("UTC")
        elo_state = {
            "last_season": str(games["SEASON_YEAR"].iloc[-1]),
            "last_synced_date": last_game_date.isoformat(),
            "processed_server_match_ids": sorted(processed_server_match_ids or []),
            "ratings": current_elo,
        }
        (out_dir / "current_elo.json").write_text(
            json.dumps(elo_state, indent=2), encoding="utf-8"
        )
    return calibrated_model, metrics


# Funkcja do odczytania modelu
def load_model(
    model_dir: str = "models",
) -> tuple[CalibratedClassifierCV, list[str], dict]:
    in_dir = Path(model_dir)
    model = joblib.load(in_dir / "calibrated_model.joblib")
    feature_cols = json.loads(
        (in_dir / "feature_cols.json").read_text(encoding="utf-8")
    )

    elo_path = in_dir / "current_elo.json"
    if elo_path.exists():
        raw_elo = json.loads(elo_path.read_text(encoding="utf-8"))
        if "ratings" in raw_elo:
            elo_state = raw_elo
        else:
            elo_state = {
                "last_season": None,
                "last_synced_date": None,
                "processed_server_match_ids": [],
                "ratings": raw_elo,
            }
    else:
        elo_state = {
            "last_season": None,
            "last_synced_date": None,
            "processed_server_match_ids": [],
            "ratings": {},
        }
    return model, feature_cols, elo_state


if __name__ == "__main__":
    raw_df = fetch_nba_info_from_server()
    games_df, feature_cols, current_elo = prepare_training_data(raw_df)

    model, metrics = train_model(
        games=games_df,
        feature_cols=feature_cols,
        current_elo=current_elo,
        tune=False,
    )
    print("Wyniki treningu i kalibracji:")
    for k, v in metrics.items():
        print(f"  {k}: {v}")
