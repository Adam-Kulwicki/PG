import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss, roc_auc_score
from xgboost import XGBClassifier

DATA_DIR = Path("data")
MODELS_DIR = Path("models")
TRAIN_CSV_PATH = DATA_DIR / "tennis_train_features.csv"
FEATURE_COLS_PATH = MODELS_DIR / "feature_cols.json"
MODEL_OUTPUT_PATH = MODELS_DIR / "calibrated_model.joblib"
METRICS_OUTPUT_PATH = MODELS_DIR / "training_metrics.json"

# Odrzucamy mecze, w których przynajmniej jeden gracz rozegrał dotąd mniej niż 5 spotkań
MIN_MATCHES_THRESHOLD = 5

# Proporcje ściśle chronologicznego podziału danych (muszą sumować się do 1.0):
# - 60% -> trening drzew XGBoost
# - 10% -> walidacja pod early stopping (wybór optymalnej liczby drzew)
# - 15% -> kalibracja prawdopodobieństw (Platt scaling / sigmoid)
# - 15% -> nietknięty zbiór testowy (ostateczna ocena vs czyste Elo)
TRAIN_FRAC = 0.60
EARLY_STOP_FRAC = 0.10
CALIB_FRAC = 0.15


"""Wczytuje tabelę cech, odrzuca okres rozbiegowy i tnie zbiór po osi czasu."""
def load_and_split_chronologically(
    csv_path: Path,
    feature_cols_path: Path,
    min_matches: int = MIN_MATCHES_THRESHOLD,
) -> tuple[dict[str, pd.DataFrame], list[str]]:
    df = pd.read_csv(filepath_or_buffer=csv_path)
    feature_cols: list[str] = json.loads(
        s=feature_cols_path.read_text(encoding="utf-8")
    )

    # Parsujemy datę do UTC i wymuszamy ścisłą kolejność chronologiczną
    df["MATCH_DATE"] = pd.to_datetime(arg=df["MATCH_DATE"], utc=True)
    df = df.sort_values(by=["MATCH_DATE", "MATCH_ID"], ascending=True).reset_index(
        drop=True
    )

    # Odrzucamy mecze rozbiegowe, gdzie gracze nie mają jeszcze wiarygodnej historii
    total_before = len(df)
    df = df[df["MIN_MATCHES_PLAYED"] >= min_matches].reset_index(drop=True)
    print(
        f"Wczytano {total_before} meczów -> po odrzuceniu cold-start "
        f"(MIN_MATCHES_PLAYED >= {min_matches}): {len(df)} meczów."
    )

    # Wyznaczamy indeksy cięcia wzdłuż osi czasu
    n = len(df)
    train_end = int(n * TRAIN_FRAC)
    val_end = int(n * (TRAIN_FRAC + EARLY_STOP_FRAC))
    calib_end = int(n * (TRAIN_FRAC + EARLY_STOP_FRAC + CALIB_FRAC))

    splits = {
        "train": df.iloc[:train_end].copy(),
        "val": df.iloc[train_end:val_end].copy(),
        "calib": df.iloc[val_end:calib_end].copy(),
        "test": df.iloc[calib_end:].copy(),
    }

    # Wypisujemy zakresy dat każdego przedziału
    for name, part in splits.items():
        d_min = part["MATCH_DATE"].min().strftime("%Y-%m-%d")
        d_max = part["MATCH_DATE"].max().strftime("%Y-%m-%d")
        print(f"  [{name.upper():5s}] {len(part):5d} meczów | {d_min} -> {d_max}")

    return splits, feature_cols


"""Konwertuje podzbiór DataFrame na macierz cech X (float32) i wektor etykiet y (int32)."""
def to_xy(
    df: pd.DataFrame,
    feature_cols: list[str],
) -> tuple[np.ndarray, np.ndarray]:
    X = df[feature_cols].to_numpy(dtype=np.float32)
    y = df["TARGET_HOME_WIN"].to_numpy(dtype=np.int32)
    return X, y




"""Trenuje silnie zregularyzowanego XGBoosta z early stoppingiem i kalibruje go metodą Platta."""
def train_and_calibrate_model(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_val: np.ndarray,
    y_val: np.ndarray,
    X_calib: np.ndarray,
    y_calib: np.ndarray,
) -> tuple[XGBClassifier, CalibratedClassifierCV]:

    # Tenis jest sportem o dużym szumie (kontuzje, słabszy dzień serwisowy),
    # dlatego celowo stosujemy płytkie drzewa (max_depth=3) i silną regularyzację L1/L2,
    # żeby model uczył się trwałych zależności, a nie zapamiętywał pojedynczych niespodzianek.
    base_model = XGBClassifier(
        n_estimators=1000,         # Maksymalna liczba drzew (zatrzyma się wcześniej przez early stopping)
        learning_rate=0.03,        # Mały krok uczenia -> stabilniejsza zbieżność na Log Lossie
        max_depth=3,               # Płytkie drzewa (max 8 liści) chronią przed przeuczeniem
        min_child_weight=25.0,     # Minimalna suma wag (hesjanów) w liściu -> blokuje drobne podziały
        subsample=0.8,             # Każde drzewo widzi losowe 80% wierszy treningowych
        colsample_bytree=0.8,      # Każde drzewo widzi losowe 80% kolumn cech
        reg_alpha=1.0,             # Regularyzacja L1 (zeruje wagi nieistotnych liści)
        reg_lambda=5.0,            # Regularyzacja L2 (wygładza skrajne wartości w liściach)
        objective="binary:logistic",  # Klasyfikacja binarna zwracająca prawdopodobieństwa
        eval_metric="logloss",     # Optymalizujemy dokładność prawdopodobieństw, a nie samo accuracy
        tree_method="hist",        # Szybki algorytm histogramowy na CPU
        early_stopping_rounds=50,  # Przerwij trening, jeśli Log Loss na X_val nie poprawi się przez 50 drzew
        random_state=42,           # Powtarzalność eksperymentów
        n_jobs=-1,                 # Wykorzystaj wszystkie rdzenie CPU
    )

    # Właściwy trening modelu bazowego z monitorowaniem zbioru walidacyjnego
    base_model.fit(
        X=X_train,
        y=y_train,
        eval_set=[(X_val, y_val)],
        verbose=False,
    )
    print(
        f"XGBoost zakończył trening na iteracji: {base_model.best_iteration} "
        f"(najlepszy val log_loss: {base_model.best_score:.5f})"
    )

    # Kalibracja Platta (sigmoid): dopina jednowymiarową regresję logistyczną na wyjściu
    # już wytrenowanego XGBoosta, uczoną wyłącznie na osobnym zbiorze X_calib.
    # Obsługujemy zarówno nowe scikit-learn >= 1.6 (FrozenEstimator), jak i starsze (cv='prefit').
    try:
        from sklearn.frozen import FrozenEstimator

        calibrated_model = CalibratedClassifierCV(
            estimator=FrozenEstimator(estimator=base_model),
            method="sigmoid",
        )
    except ImportError:
        calibrated_model = CalibratedClassifierCV(
            estimator=base_model,
            method="sigmoid",
            cv="prefit",
        )

    calibrated_model.fit(X=X_calib, y=y_calib)
    return base_model, calibrated_model



"""Wylicza komplet 4 metryk jakości prawdopodobieństw i klasyfikacji."""
def compute_metrics(y_true: np.ndarray, probs: np.ndarray) -> dict[str, float]:
    safe_probs = np.clip(a=probs, a_min=1e-6, a_max=1.0 - 1e-6)
    preds = (safe_probs >= 0.5).astype(dtype=np.int32)
    return {
        "log_loss": round(float(log_loss(y_true=y_true, y_proba=safe_probs)), 5),
        "brier_score": round(float(brier_score_loss(y_true=y_true, y_proba=safe_probs)), 5),
        "roc_auc": round(float(roc_auc_score(y_true=y_true, y_score=safe_probs)), 5),
        "accuracy": round(float(accuracy_score(y_true=y_true, y_pred=preds)), 5),
    }


"""Drukuje tabelę porównawczą na zbiorze testowym oraz ranking ważności cech."""
def print_evaluation_report(
    test_df: pd.DataFrame,
    y_test: np.ndarray,
    elo_probs: np.ndarray,
    raw_probs: np.ndarray,
    cal_probs: np.ndarray,
    base_model: XGBClassifier,
    feature_cols: list[str],
) -> dict:
    results = {
        "pure_elo_baseline": compute_metrics(y_true=y_test, probs=elo_probs),
        "xgb_raw": compute_metrics(y_true=y_test, probs=raw_probs),
        "xgb_calibrated": compute_metrics(y_true=y_test, probs=cal_probs),
    }

    print("\n=== WYNIKI NA ZBIORZE TESTOWYM (NIETKNIĘTA PRZYSZŁOŚĆ) ===")
    print(f"{'Model':<22} | {'LogLoss (↓)':<11} | {'Brier (↓)':<10} | {'ROC-AUC (↑)':<11} | {'Acc (↑)':<8}")
    print("-" * 74)
    for model_name, m in results.items():
        print(
            f"{model_name:<22} | {m['log_loss']:<11.5f} | {m['brier_score']:<10.5f} | "
            f"{m['roc_auc']:<11.5f} | {m['accuracy']:<8.5f}"
        )

    # Rozbicie jakości skalibrowanego modelu osobno dla ATP i WTA
    tour_breakdown = {}
    print("\n=== ROZBICIE NA TOUR (XGBOOST SKALIBROWANY vs ELO) ===")
    for tour in ("ATP", "WTA"):
        mask = (test_df["TOUR"] == tour).to_numpy()
        if mask.sum() == 0:
            continue
        m_cal = compute_metrics(y_true=y_test[mask], probs=cal_probs[mask])
        m_elo = compute_metrics(y_true=y_test[mask], probs=elo_probs[mask])
        tour_breakdown[tour] = {"xgb_calibrated": m_cal, "pure_elo": m_elo, "n": int(mask.sum())}
        print(
            f"  {tour} (n={int(mask.sum()):4d}) | "
            f"XGB LogLoss={m_cal['log_loss']:.5f} (Acc={m_cal['accuracy']:.4f}) vs "
            f"Elo LogLoss={m_elo['log_loss']:.5f} (Acc={m_elo['accuracy']:.4f})"
        )

    # Top 10 najważniejszych cech według wewnętrznej miary ważności XGBoosta (gain)
    importances = base_model.feature_importances_
    order = np.argsort(a=importances)[::-1]
    top_features = {
        feature_cols[idx]: round(float(importances[idx]), 5) for idx in order[:10]
    }
    print("\n=== TOP 10 NAJWAŻNIEJSZYCH CECH (XGBOOST) ===")
    for feat_name, score in top_features.items():
        print(f"  {feat_name:<26}: {score:.5f}")

    return {
        "overall": results,
        "by_tour": tour_breakdown,
        "top_10_features": top_features,
    }


if __name__ == "__main__":
    # 1. Wczytanie danych i chronologiczny podział na 4 rozłączne zbiory
    splits, feature_cols = load_and_split_chronologically(
        csv_path=TRAIN_CSV_PATH,
        feature_cols_path=FEATURE_COLS_PATH,
    )

    X_train, y_train = to_xy(df=splits["train"], feature_cols=feature_cols)
    X_val, y_val = to_xy(df=splits["val"], feature_cols=feature_cols)
    X_calib, y_calib = to_xy(df=splits["calib"], feature_cols=feature_cols)
    X_test, y_test = to_xy(df=splits["test"], feature_cols=feature_cols)

    # 2. Trening XGBoosta oraz kalibracja prawdopodobieństw
    base_model, calibrated_model = train_and_calibrate_model(
        X_train=X_train,
        y_train=y_train,
        X_val=X_val,
        y_val=y_val,
        X_calib=X_calib,
        y_calib=y_calib,
    )

    # 3. Predykcje prawdopodobieństwa klasy 1 (wygrana HOME) na zbiorze testowym
    elo_test_probs = splits["test"]["ELO_WIN_PROB_HOME"].to_numpy(dtype=np.float64)
    raw_test_probs = base_model.predict_proba(X=X_test)[:, 1]
    cal_test_probs = calibrated_model.predict_proba(X=X_test)[:, 1]

    # 4. Wydruk raportu i zapis artefaktów na dysk
    report = print_evaluation_report(
        test_df=splits["test"],
        y_test=y_test,
        elo_probs=elo_test_probs,
        raw_probs=raw_test_probs,
        cal_probs=cal_test_probs,
        base_model=base_model,
        feature_cols=feature_cols,
    )

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(value=calibrated_model, filename=MODEL_OUTPUT_PATH)

    metrics_payload = {
        "model_version": "1.0",
        "min_matches_threshold": MIN_MATCHES_THRESHOLD,
        "best_iteration": int(base_model.best_iteration),
        "n_features": len(feature_cols),
        "split_sizes": {k: len(v) for k, v in splits.items()},
        "evaluation": report,
    }
    METRICS_OUTPUT_PATH.write_text(
        data=json.dumps(obj=metrics_payload, indent=2),
        encoding="utf-8",
    )

    print(f"\nZapisano skalibrowany model: {MODEL_OUTPUT_PATH}")
    print(f"Zapisano raport metryk v1.0: {METRICS_OUTPUT_PATH}")
