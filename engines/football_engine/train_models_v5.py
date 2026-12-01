#!/usr/bin/env python3
"""V5: chronologiczna ocena modeli CatBoost, niezależnego Poissona i Dixona-Colesa.

Dane wejściowe: data/features/matches_features_extended.parquet, wygenerowane
przez features_extended.py. Prognozy dla lat 2021–2025 są spoza próby treningowej:
model dla każdego roku prognozy jest trenowany wyłącznie na wcześniejszych sezonach.
Liczba iteracji CatBoost jest dobierana przy użyciu ostatniego wcześniejszego sezonu
jako wewnętrznego zbioru walidacyjnego; następnie model jest ponownie trenowany
na wszystkich sezonach poprzedzających rok prognozy.

Parametr rho Dixona-Colesa jest dopasowywany w walidacji wewnętrznej przy użyciu
historycznych prognoz intensywności bramek spoza próby treningowej. Parametry
łączenia modeli są aktualizowane co sezon wyłącznie na podstawie wcześniejszych
prognoz kroczących. Wyniki mają charakter eksploracyjny: wcześniejsze okresy
testowe były już analizowane.

Ten plik nie wymaga lokalnych plików wynikowych treningu z innych modułów;
jest samodzielny poza standardowymi zależnościami zewnętrznymi.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from scipy.optimize import minimize_scalar
from scipy.stats import poisson
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import PoissonRegressor
from sklearn.metrics import accuracy_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

CLASSES = ["HOME", "DRAW", "AWAY"]
CATEGORICAL = ["competition_name"]
NUMERIC = ["home_elo", "away_elo", "elo_diff", "home_previous_games", "away_previous_games",
           "home_rest_days", "away_rest_days"]
for side in ("home", "away"):
    for n in (5, 10):
        for field in ("points", "goals_for", "goals_against", "shots", "shots_on_target", "corners"):
            NUMERIC.append(f"{side}_{field}_avg{n}")
            if field in ("shots", "shots_on_target", "corners"):
                NUMERIC.append(f"{side}_{field}_observed{n}")
for side in ("home", "away"):
    for venue in ("overall", side):
        NUMERIC.append(f"{side}_{venue}_games_history")
        for field in ("points", "goals_for", "goals_against", "shots", "shots_on_target",
                      "corners", "fouls", "yellow_cards", "red_cards"):
            NUMERIC.append(f"{side}_{venue}_{field}_ewm")
    NUMERIC.extend([f"{side}_opponent_elo_ewm", f"{side}_opponent_elo_observed",
                    f"{side}_{side}_previous_games"])
NUMERIC.extend(["h2h_games", "h2h_weight_mass", "h2h_neff", "h2h_home_goal_diff_ewm",
                "h2h_home_win_prob", "h2h_home_draw_prob", "h2h_home_loss_prob"])
FEATURES = CATEGORICAL + list(dict.fromkeys(NUMERIC))


def normalized(p):
    p = np.asarray(p, dtype=float)
    if p.ndim != 2 or p.shape[1] != 3 or not np.isfinite(p).all():
        raise ValueError("Niepoprawna macierz prawdopodobieństw")
    if (p < -1e-10).any():
        raise ValueError("Ujemne prawdopodobieństwa")
    p = np.clip(p, 1e-15, None)
    return p / p.sum(axis=1, keepdims=True)


def cat_proba(model, frame):
    indices = [list(model.classes_).index(c) for c in CLASSES]
    return normalized(model.predict_proba(frame[FEATURES])[:, indices])


def goal_proba(lh, la):
    # Sumuj po bramkach gości; funkcja przeżycia rozkładu Poissona uwzględnia wszystkie wyższe wyniki gospodarzy.
    k = np.arange(46, dtype=int)
    away_p = poisson.pmf(k[None, :], la[:, None])
    home_p = poisson.pmf(k[None, :], lh[:, None])
    win = (away_p * poisson.sf(k[None, :], lh[:, None])).sum(axis=1)
    draw = (away_p * home_p).sum(axis=1)
    loss = np.maximum(0.0, 1.0 - win - draw)
    return normalized(np.column_stack([win, draw, loss]))


def loss(y, p):
    p = normalized(p)
    idx = np.array([CLASSES.index(x) for x in y], dtype=int)
    return float(-np.log(p[np.arange(len(idx)), idx]).mean())


def score(y, p):
    p = normalized(p)
    y = np.asarray(y)
    idx = np.array([CLASSES.index(x) for x in y])
    bs = np.mean(np.sum((p - np.eye(3)[idx]) ** 2, axis=1))
    return {"n": len(y), "accuracy": round(float(accuracy_score(y, np.asarray(CLASSES)[p.argmax(axis=1)])), 5),
            "log_loss": round(loss(y, p), 5), "brier_score": round(float(bs), 5)}


def temperature(p, temp):
    # Softmax(log(p)/T) bez przepełnienia numerycznego; T>1 spłaszcza rozkład prawdopodobieństw.
    logits = np.log(normalized(p)) / temp
    logits -= logits.max(axis=1, keepdims=True)
    exp_logits = np.exp(logits)
    return normalized(exp_logits)


def fit_cat(frame, iterations, eval_frame=None):
    model = CatBoostClassifier(iterations=int(iterations), depth=5, learning_rate=0.035,
                               l2_leaf_reg=5, loss_function="MultiClass", eval_metric="MultiClass",
                               random_seed=42, verbose=False, allow_writing_files=False, thread_count=-1)
    kw = {"cat_features": CATEGORICAL}
    if eval_frame is not None:
        kw["eval_set"] = (eval_frame[FEATURES], eval_frame["result"])
        kw["early_stopping_rounds"] = 90
    model.fit(frame[FEATURES], frame["result"], **kw)
    return model



def prepare(df):
    required = FEATURES + ["season", "status", "result", "home_goals", "away_goals", "match_date"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Brakujące kolumny: {missing[:15]}. Najpierw uruchom features_extended.py.")
    df = df.loc[df["status"].eq("FINISHED") & df["result"].isin(CLASSES)].copy()
    df["year"] = pd.to_numeric(df["season"].astype(str).str[:4], errors="coerce")
    df = df[df["year"].between(2016, 2025)].copy()
    if df.empty:
        raise ValueError("Brak zakończonych meczów z sezonów 2016–2025")
    if "match_id" in df.columns and df["match_id"].duplicated().any():
        raise ValueError("Powtórzone wartości match_id")
    df["match_date"] = pd.to_datetime(df["match_date"], errors="coerce", utc=True)
    if df["match_date"].isna().any():
        raise ValueError("Niepoprawna wartość match_date")
    df = df.sort_values(["match_date", "season"], kind="stable").reset_index(drop=True)
    for col in CATEGORICAL:
        df[col] = df[col].fillna("UNKNOWN").astype(str)
    df[NUMERIC] = df[NUMERIC].apply(pd.to_numeric, errors="coerce")
    df[["home_goals", "away_goals"]] = df[["home_goals", "away_goals"]].apply(pd.to_numeric, errors="raise")
    return df



# === Niezależne regresje Poissona i korekta Dixona-Colesa ===

def fit_goal_models(train):
    """Dopasuj przetwarzanie wstępne wyłącznie na zbiorze treningowym, a następnie dwa modele GLM Poissona z regularyzacją L2."""
    transform = ColumnTransformer([
        ("numeric", Pipeline([
            ("imputer", SimpleImputer(strategy="median", add_indicator=True,
                                       keep_empty_features=True)),
            ("scaler", StandardScaler()),
        ]), [c for c in FEATURES if c not in CATEGORICAL]),
        ("categorical", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
    ], sparse_threshold=0)
    X = transform.fit_transform(train[FEATURES])
    home = PoissonRegressor(alpha=1.0, max_iter=1500)
    away = PoissonRegressor(alpha=1.0, max_iter=1500)
    home.fit(X, train["home_goals"])
    away.fit(X, train["away_goals"])
    return transform, home, away


def expected_goals(models, frame):
    transform, home, away = models
    X = transform.transform(frame[FEATURES])
    lh = np.asarray(home.predict(X), dtype=float)
    la = np.asarray(away.predict(X), dtype=float)
    if not (np.isfinite(lh).all() and np.isfinite(la).all()) or (lh <= 0).any() or (la <= 0).any():
        raise ValueError("Niepoprawne intensywności bramek w modelu Poissona")
    return lh, la


def dc_bounds(lh, la):
    """Zachowawcze granice rho zapewniające dodatniość czterech współczynników korekty DC.

    Stosujemy jeden wspólny bezpieczny zakres dla intensywności bramek w walidacji
    i prognozach; rho jest dopasowywane wyłącznie do historycznych wyników walidacji wewnętrznej.
    """
    max_lh = max(float(np.max(lh)), 1e-8)
    max_la = max(float(np.max(la)), 1e-8)
    max_prod = max(float(np.max(lh * la)), 1e-8)
    lower = max(-0.15, -0.95 / max_lh, -0.95 / max_la)
    upper = min(0.15, 0.95 / max_prod, 0.95)
    if lower >= upper:
        return 0.0, 0.0
    return lower, upper


def dc_tau(home_goals, away_goals, lh, la, rho):
    """Współczynniki korekty Dixona-Colesa dla niskich wyników bramkowych.

    Obowiązują dla bazowego modelu niezależnych rozkładów Poissona. Dla pozostałych wyników tau=1.
    """
    gh = np.asarray(home_goals, dtype=int)
    ga = np.asarray(away_goals, dtype=int)
    tau = np.ones(gh.shape, dtype=float)
    m00 = (gh == 0) & (ga == 0)
    m01 = (gh == 0) & (ga == 1)
    m10 = (gh == 1) & (ga == 0)
    m11 = (gh == 1) & (ga == 1)
    tau[m00] = 1 - lh[m00] * la[m00] * rho
    tau[m01] = 1 + lh[m01] * rho
    tau[m10] = 1 + la[m10] * rho
    tau[m11] = 1 - rho
    return tau


def fit_rho(gh, ga, lh, la):
    """Estymacja największej wiarygodności na historycznych prognozach intensywności bramek Poissona spoza próby treningowej.

    Optymalizuj wyłącznie współczynniki korekty; bazowa ujemna log-wiarygodność Poissona nie zależy od rho.
    """
    lower, upper = dc_bounds(lh, la)
    if lower >= upper or len(gh) < 30:
        return 0.0
    def objective(rho):
        tau = dc_tau(gh, ga, lh, la, rho)
        if (tau <= 0).any() or not np.isfinite(tau).all():
            return np.inf
        return float(-np.log(tau).sum())
    result = minimize_scalar(objective, bounds=(lower, upper), method="bounded")
    choices = [(0.0, objective(0.0)), (float(result.x), float(result.fun))]
    return float(min(choices, key=lambda x: x[1])[0])


def dc_proba(lh, la, rho):
    """Dokładna korekta prawdopodobieństw 1X2 dla niezależnych rozkładów Poissona.

    p_H_DC = p_H_P + delta, p_A_DC = p_A_P + delta,
    p_D_DC = p_D_P - 2*delta, gdzie delta=rho*P_P(1,1).
    """
    base = goal_proba(lh, la)
    delta = rho * np.exp(-lh-la) * lh * la
    adjusted = base.copy()
    adjusted[:, 0] += delta
    adjusted[:, 1] -= 2 * delta
    adjusted[:, 2] += delta
    if (adjusted < -1e-8).any():
        raise ValueError("Ujemne prawdopodobieństwa DC: rho jest poza dopuszczalnym zakresem")
    return normalized(adjusted)


def make_folds(df, first, last, iterations):
    outputs, diagnostics = [], []
    for yr in range(first, last+1):
        inner_year = yr-1
        early = df.loc[df["year"] < inner_year]
        inner = df.loc[df["year"] == inner_year]
        train = df.loc[df["year"] < yr]
        future = df.loc[df["year"] == yr]
        if min(map(len, (early,inner,train,future))) == 0:
            raise ValueError(f"Niewystarczające dane do prognozy na rok {yr}")
        if early["result"].nunique()!=3 or train["result"].nunique()!=3:
            raise ValueError(f"Brak klas wyników w zbiorze treningowym dla roku {yr}")
        print(f"Prognoza {yr}/{yr+1}: wcześniejsze={len(early)} walidacyjne={len(inner)} "
              f"treningowe={len(train)} prognozowane={len(future)}", flush=True)
        # Dobór złożoności CatBoost musi nastąpić przed prognozowanym rokiem.
        tuned = fit_cat(early, iterations, eval_frame=inner)
        best_iter = max(1, int(tuned.best_iteration_) + 1)
        cp = cat_proba(fit_cat(train, best_iter), future)
        # Model Poissona w walidacji wewnętrznej prognozuje historyczne mecze na podstawie jeszcze wcześniejszych danych.
        # Pozwala to oszacować rho bez dopasowania do bramek z ocenianego roku.
        inner_models = fit_goal_models(early)
        lh_inner, la_inner = expected_goals(inner_models, inner)
        rho = fit_rho(inner["home_goals"].to_numpy(dtype=int),
                      inner["away_goals"].to_numpy(dtype=int), lh_inner, la_inner)
        full_models = fit_goal_models(train)
        lh, la = expected_goals(full_models, future)
        # Sprawdź dopuszczalność rho również dla przyszłych intensywności (bez korzystania z przyszłych wyników bramkowych).
        lo, hi = dc_bounds(np.r_[lh_inner, lh], np.r_[la_inner, la])
        rho = float(np.clip(rho, lo, hi))
        pp = goal_proba(lh, la)
        dp = dc_proba(lh, la, rho)
        cols = [c for c in ["match_id", "match_date", "season", "competition_name",
                            "home_name", "away_name", "result", "home_goals", "away_goals"]
                if c in future.columns]
        out = future[cols].copy()
        out["year"] = yr
        out["lambda_home"] = lh
        out["lambda_away"] = la
        out["rho"] = rho
        for name,p in (("cat",cp),("poisson",pp),("dc",dp)):
            for k, label in enumerate(CLASSES):
                out[f"{name}_{label.lower()}"] = p[:,k]
        outputs.append(out)
        diagnostics.append({"forecast_season":f"{yr}-{yr+1}",
                            "train_matches":int(len(train)),"inner_validation":int(len(inner)),
                            "forecast_matches":int(len(future)),
                            "catboost_iterations":best_iter,"dc_rho":round(rho,6),
                            "catboost":score(future["result"],cp),
                            "poisson":score(future["result"],pp),
                            "dixon_coles":score(future["result"],dp)})
    return pd.concat(outputs, ignore_index=True), diagnostics


def probabilities(frame, prefix):
    return frame[[f"{prefix}_{c.lower()}" for c in CLASSES]].to_numpy(dtype=float)


def fit_temperature(y, cat):
    obj = lambda logt: loss(y, temperature(cat, np.exp(logt)))
    opt = minimize_scalar(obj, bounds=(np.log(0.5), np.log(3)), method="bounded")
    return float(min(((1.0, obj(0.0)), (float(np.exp(opt.x)),float(opt.fun))),
                     key=lambda x:x[1])[0])


def fit_alpha(y, cat, other, shrink_to=None, penalty=0.0):
    """Optymalizuj mieszankę prawdopodobieństw; opcjonalnie ściągaj parametr ligi do globalnego alpha."""
    def obj(alpha):
        blend = alpha*other + (1-alpha)*cat
        value = loss(y, blend)
        if shrink_to is not None:
            value += penalty * (alpha-shrink_to)**2
        return value
    opt = minimize_scalar(obj, bounds=(0,1), method="bounded")
    return float(min(((0.0,obj(0.0)),(1.0,obj(1.0)),(float(opt.x),float(opt.fun))),
                     key=lambda x:x[1])[0])


def apply_chronological_blends(pred, first, penalty, min_league, initial_alpha):
    """Parametry sezonu y są dopasowywane wyłącznie do prognoz OOF z sezonów wcześniejszych niż y.

    W pierwszym roku używany jest nieskalibrowany CatBoost oraz globalne alpha równe initial_alpha.
    Porównanie modeli DC i Poissona jest obliczane po ocenie sezonu
    i nigdy nie służy do wyboru najlepszego modelu dla bieżącego roku.
    """
    pred = pred.copy()
    history = []
    for yr in sorted(pred["year"].unique()):
        current_idx = pred.index[pred["year"] == yr]
        current = pred.loc[current_idx]
        previous = pred.loc[pred["year"] < yr]
        if previous.empty:
            temp=1.0
            alpha=float(initial_alpha)
            league_alphas={}
        else:
            past_y=previous["result"].to_numpy()
            past_cat=probabilities(previous,"cat")
            past_dc=probabilities(previous,"dc")
            temp=fit_temperature(past_y, past_cat)
            cat_cal=temperature(past_cat,temp)
            alpha=fit_alpha(past_y,cat_cal,past_dc)
            league_alphas={}
            for league,group in previous.groupby("competition_name"):
                if len(group) < min_league:
                    continue
                group_cal=temperature(probabilities(group,"cat"), temp)
                league_alphas[league]=fit_alpha(group["result"].to_numpy(),
                    group_cal,probabilities(group,"dc"),shrink_to=alpha,penalty=penalty)
        cp=temperature(probabilities(current,"cat"),temp)
        dp=probabilities(current,"dc")
        mix=normalized(alpha*dp+(1-alpha)*cp)
        a_league=current["competition_name"].map(league_alphas).fillna(alpha).to_numpy(dtype=float)
        mix_league=normalized(a_league[:,None]*dp+(1-a_league[:,None])*cp)
        for name,p in (("cat_cal",cp),("hybrid_global",mix),("hybrid_league",mix_league)):
            for k,label in enumerate(CLASSES):
                pred.loc[current_idx,f"{name}_{label.lower()}"]=p[:,k]
        pred.loc[current_idx,"temperature_used"]=temp
        pred.loc[current_idx,"alpha_global_used"]=alpha
        pred.loc[current_idx,"alpha_league_used"]=a_league
        history.append({"season":f"{yr}-{yr+1}","past_oof_matches":len(previous),
                        "temperature":round(temp,6),"alpha_global":round(alpha,6),
                        "league_alphas":{k:round(v,6) for k,v in sorted(league_alphas.items())}})
    return pred,history


def calibration_rows(y,p,bins=10):
    p=normalized(p)
    y=np.asarray(y)
    rows=[]
    for k,label in enumerate(CLASSES):
        for b in range(bins):
            low,high=b/bins,(b+1)/bins
            keep=(p[:,k]>=low) & ((p[:,k]<high) if b<bins-1 else (p[:,k]<=high))
            if not keep.any():
                continue
            rows.append({"outcome":label,"bin_min":low,"bin_max":high,
                         "count":int(keep.sum()),"mean_predicted":float(p[keep,k].mean()),
                         "observed_frequency":float(np.mean(y[keep]==label))})
    return rows


def summary(frame):
    return {name:score(frame["result"].to_numpy(),probabilities(frame,name))
            for name in ("cat","cat_cal","poisson","dc","hybrid_global","hybrid_league")}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input",type=Path,default=Path("data/features/matches_features_extended.parquet"))
    ap.add_argument("--output-dir",type=Path,default=Path("reports_v5"))
    ap.add_argument("--iterations",type=int,default=1200)
    ap.add_argument("--first-year",type=int,default=2021)
    ap.add_argument("--last-year",type=int,default=2025)
    ap.add_argument("--evaluation-from",type=int,default=2024)
    ap.add_argument("--league-penalty",type=float,default=0.03,
                    help="Kara L2 za odchylenie od globalnego alpha, w jednostkach średniej ujemnej log-wiarygodności")
    ap.add_argument("--min-league-history",type=int,default=100)
    ap.add_argument("--initial-alpha",type=float,default=0.0,
                    help="Domyślna waga DC w mieszance dla pierwszego sezonu prognoz OOF")
    args=ap.parse_args()
    if not 2017<=args.first_year<=args.last_year<=2025:
        ap.error("Lata muszą spełniać warunek 2017 <= first-year <= last-year <= 2025")
    if not args.first_year < args.evaluation_from <= args.last_year:
        ap.error("evaluation-from musi dzielić sezony prognoz OOF na dwa niepuste okresy")
    if args.iterations < 1 or args.min_league_history < 1 or args.league_penalty < 0 or not 0<=args.initial_alpha<=1:
        ap.error("Niepoprawne hiperparametry")
    df=prepare(pd.read_parquet(args.input))
    pred,folds=make_folds(df,args.first_year,args.last_year,args.iterations)
    pred,params=apply_chronological_blends(pred,args.first_year,args.league_penalty,
                                          args.min_league_history,args.initial_alpha)
    pred["period"]=np.where(pred["year"]<args.evaluation_from,"development","evaluation")
    by_period={str(k):summary(g) for k,g in pred.groupby("period")}
    by_season={str(k):summary(g) for k,g in pred.groupby("season")}
    by_league={str(k):summary(g) for k,g in pred.groupby("competition_name")}
    eval_frame=pred[pred["period"]=="evaluation"]
    by_league_evaluation={str(k):summary(g) for k,g in eval_frame.groupby("competition_name")}
    report={"data_rows":len(df),"features":len(FEATURES),
            "folds":folds,"blend_parameters_by_season":params,
            "by_period":by_period,"by_season":by_season,"by_league":by_league,
            "by_league_evaluation":by_league_evaluation,
            "methodology":{
                "rho":"Parametr rho Dixona-Colesa dobrany na podstawie intensywności bramek z prognoz OOF Poissona z poprzedniego sezonu",
                "temperature":"Ponowne dopasowanie wyłącznie na prognozach OOF CatBoost z wcześniejszych sezonów",
                "alpha":"Ponowne dopasowanie wyłącznie na prognozach OOF CatBoost i Dixona-Colesa z wcześniejszych sezonów",
                "league_alpha":"Parametr alpha ligi dopasowany na prognozach OOF i ściągany do globalnie dopasowanego alpha",
                "first_year":"Używa temperature=1 i początkowego alpha podanego przez użytkownika; brak wcześniejszych prognoz OOF",
                "evaluation_from":args.evaluation_from,
                "warnings":[
                    "Wcześniej analizowane sezony oceny mają charakter eksploracyjny i nie stanowią niezależnego testu końcowego.",
                    "Należy zweryfikować dostępność Elo przed meczem, aby uniknąć wycieku informacji.",
                    "Zapisywane są wyłącznie wyniki oceny kroczącej, bez końcowych modeli gotowych do wdrożenia.",
                    "Rho jest dopasowywane na jednym bezpośrednio poprzedzającym sezonie; należy sprawdzić jego stabilność.",
                    "Wagi poszczególnych lig są bardziej elastyczne; przed ich przyjęciem porównaj je z wagą globalną."]}}
    args.output_dir.mkdir(parents=True,exist_ok=True)
    pred.to_csv(args.output_dir/"rolling_predictions.csv",index=False)
    (args.output_dir/"metrics.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    pd.DataFrame(params).to_json(args.output_dir/"blend_history.json",orient="records",indent=2)
    pd.DataFrame(calibration_rows(eval_frame["result"].to_numpy(),
                     probabilities(eval_frame,"hybrid_global"))).to_csv(
                         args.output_dir/"calibration_global.csv",index=False)
    pd.DataFrame(calibration_rows(eval_frame["result"].to_numpy(),
                     probabilities(eval_frame,"hybrid_league"))).to_csv(
                         args.output_dir/"calibration_league.csv",index=False)
    print(json.dumps({"by_period":by_period,"by_league_evaluation":by_league_evaluation,
                      "blend_parameters_by_season":params},ensure_ascii=False,indent=2))
    print(f"Zapisano wyniki V5 w {args.output_dir}")


if __name__=="__main__":
    main()
