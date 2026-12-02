from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from xgboost import XGBClassifier

from monte_carlo import run_monte_carlo
from prepare_data import (
    build_matchup_features,
    fetch_matches_from_server,
    fetch_nba_info_from_server,
    prepare_training_data,
    resolve_team_abbr,
    update_elo_single_game,
)
from send import send_prediction_to_backend


def run_historical_pipeline(
    train_until_season: str = "2024-25",
    n_simulations: int = 1000,
    send_to_server: bool = False,
    seed: int = 1,
) -> None:
    finished_matches = fetch_matches_from_server(status="FINISHED")
    raw_df = fetch_nba_info_from_server(finished_matches=finished_matches)

    # Przygotowanie zbioru treningowego bez data leakage
    games_df, feature_cols, _ = prepare_training_data(raw_df)

    train_pool = games_df[games_df["SEASON_YEAR"] <= train_until_season].reset_index(
        drop=True
    )
    if len(train_pool) < 100:
        raise ValueError(
            f"Za mało meczów treningowych ({len(train_pool)}) dla sezounu {train_until_season}. "
        )

    # 85% na trening XGBoost, 15% na kalibrację prawdopodobieństw
    split_idx = int(len(train_pool) * 0.85)
    tr_df = train_pool.iloc[:split_idx]
    cal_df = train_pool.iloc[split_idx:]

    base_model = XGBClassifier(
        n_estimators=200,
        max_depth=3,
        learning_rate=0.03,
        subsample=0.8,
        colsample_bytree=0.8,
        eval_metric="logloss",
        random_state=seed,
    )
    base_model.fit(tr_df[feature_cols], tr_df["TARGET_HOME_WIN"], verbose=False)

    model = CalibratedClassifierCV(
        estimator=FrozenEstimator(base_model),
        method="sigmoid",
    )
    model.fit(cal_df[feature_cols], cal_df["TARGET_HOME_WIN"])

    # Odtwarzamy stan Elo dokładnie na koniec okresu treningowego
    _, _, elo_state = prepare_training_data(
        raw_df[raw_df["SEASON_YEAR"] <= train_until_season]
    )

    # Sortujemy mecze do przetestowania chronologicznie (ignorując wynik podczas budowania cech)
    future_matches = [
        m
        for m in finished_matches
        if m["season"] > train_until_season
        and m.get("home_score") is not None
        and m.get("away_score") is not None
    ]
    future_matches.sort(key=lambda m: (m["match_date"], m["id"]))

    last_season = train_until_season
    y_true, y_prob = [], []

    for m in future_matches:
        # Soft reset Elo przy przejściu na nowy sezon
        if m["season"] != last_season:
            for team, rating in elo_state.items():
                elo_state[team] = 0.75 * rating + 375.0
            last_season = m["season"]

        h_abbr = resolve_team_abbr(m["home_name"])
        a_abbr = resolve_team_abbr(m["away_name"])

        # build_matchup_features bierze tylko mecze z GAME_DATE < match_date zero data leakagu
        feats, covs = build_matchup_features(
            df=raw_df,
            current_elo=elo_state,
            home_team=h_abbr,
            away_team=a_abbr,
            players_df=None,
            missing_home=None,
            missing_away=None,
            match_date=m["match_date"],
        )

        sim = run_monte_carlo(
            model=model,
            base_features=feats,
            feature_cols=feature_cols,
            cov_matrices=covs,
            n_simulations=n_simulations,
            seed=seed,
        )

        prob_home = sim["home_win_prob"]
        home_won = int(m["home_score"] > m["away_score"])
        y_true.append(home_won)
        y_prob.append(prob_home)

        if send_to_server:
            resp = send_prediction_to_backend(
                match_id=m["id"],
                mc_result=sim,
                base_features=feats,
            )
            print(
                f"[OK] Sezon {m['season']} | Mecz #{m['id']} ({h_abbr} vs {a_abbr}) "
                f"P(H)={prob_home:.2%} | Wynik={'H' if home_won else 'A'} | pred_id={resp.get('id')}"
            )

        # Dopiero PO wysłaniu predykcji aktualizujemy ranking Elo o wynik tego meczu
        elo_state = update_elo_single_game(
            elo=elo_state,
            home_team=h_abbr,
            away_team=a_abbr,
            home_won=bool(home_won),
        )

    preds = [int(p >= 0.5) for p in y_prob]
    print(f"Accuracy:          {accuracy_score(y_true, preds):.2%}")
    print(f"Log-loss:          {log_loss(y_true, y_prob):.4f}")
    print(f"Brier score:       {brier_score_loss(y_true, y_prob):.4f}")


if __name__ == "__main__":
    run_historical_pipeline(train_until_season="2024-2025", send_to_server=False)
