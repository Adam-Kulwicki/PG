import numpy as np
import pandas as pd
from prepare_data import (
    BASE_SIM_COLS,
    load_server_data,
    build_matchup_features,
    resolve_team_abbr,
)
from train import load_model
from send import send_prediction_to_backend


def run_monte_carlo(
    model,
    base_features: pd.Series,
    feature_cols: list[str],
    cov_matrices: dict[str, np.ndarray],
    n_simulations: int = 10000,
    seed: int | None = None,
) -> dict:

    # Tworzymy macierzy możliwych scenariuszy
    base_row = base_features[feature_cols].to_numpy(dtype=float)
    sim_df = pd.DataFrame(
        np.tile(base_row, (n_simulations, 1)),
        columns=feature_cols,
    )

    rng = np.random.default_rng(seed)
    zeros = np.zeros(len(BASE_SIM_COLS))

    # Skalowanie macierzy kowariancji pojedynczego meczu
    # do wariacnji średnich krocząchych z teorii szeregów czasowych:
    # dla okna N wynosi ~ 2 / (2*N - 1) co jest równe około 1/N, stąd
    # teoretyczna wariancja średnich kroczących EWM:
    # dla 5 meczy wynosi ok. 0.20, a dla 15 wynosi ok. 1/15
    pace_idx = BASE_SIM_COLS.index("PACE")
    var_scale_5 = 0.20
    var_scale_15 = 1.0 / 15.0

    # Tworzymy wielowymiarowy rozkład normalny, który jest skorelowany
    # między statystykami drużyny typu offensive rating z efficeny
    noise_5 = {}
    noise_15 = {}
    for suffix in ("HOME", "AWAY"):
        cov = cov_matrices[suffix]
        noise_5[suffix] = rng.multivariate_normal(
            zeros, cov * var_scale_5, size=n_simulations
        )
        noise_15[suffix] = rng.multivariate_normal(
            zeros, cov * var_scale_15, size=n_simulations
        )

    # Tempo gry jest wspólne dla obu drużyn w tym samym meczu - uśredniamy szum tempa
    # Tworzymy szum wspólny
    shared_pace_noise_5 = 0.5 * (
        noise_5["HOME"][:, pace_idx] + noise_5["AWAY"][:, pace_idx]
    )
    shared_pace_noise_15 = 0.5 * (
        noise_15["HOME"][:, pace_idx] + noise_15["AWAY"][:, pace_idx]
    )
    noise_5["HOME"][:, pace_idx] = shared_pace_noise_5
    noise_5["AWAY"][:, pace_idx] = shared_pace_noise_5
    noise_15["HOME"][:, pace_idx] = shared_pace_noise_15
    noise_15["AWAY"][:, pace_idx] = shared_pace_noise_15

    # Tworzymy scenariusze raz druzyna gra dobrze innym razem to nie ich dzien (na podstawie szumu)
    for suffix in ("HOME", "AWAY"):
        for idx, col in enumerate(BASE_SIM_COLS):
            sim_df[f"{col}_EWM5_{suffix}"] += noise_5[suffix][:, idx]
            sim_df[f"{col}_EWM15_{suffix}"] += noise_15[suffix][:, idx]

        sim_df[f"NET_RATING_EWM5_{suffix}"] = (
            sim_df[f"OFF_RATING_EWM5_{suffix}"] - sim_df[f"DEF_RATING_EWM5_{suffix}"]
        )
        sim_df[f"NET_RATING_EWM15_{suffix}"] = (
            sim_df[f"OFF_RATING_EWM15_{suffix}"] - sim_df[f"DEF_RATING_EWM15_{suffix}"]
        )

    sim_df["DIFF_NET_RTG_15"] = (
        sim_df["NET_RATING_EWM15_HOME"] - sim_df["NET_RATING_EWM15_AWAY"]
    )
    sim_df["DIFF_NET_RTG_5"] = (
        sim_df["NET_RATING_EWM5_HOME"] - sim_df["NET_RATING_EWM5_AWAY"]
    )
    sim_df["EXPECTED_PACE"] = (
        sim_df["PACE_EWM15_HOME"] + sim_df["PACE_EWM15_AWAY"]
    ) / 2.0

    probs_home = model.predict_proba(sim_df[feature_cols])[:, 1]
    probs_away = 1.0 - probs_home

    mean_home = float(np.mean(probs_home))
    mean_away = 1.0 - mean_home
    # Tworzymy przedzialy ufnosci (80%)
    # p10 to 10% najgorszych przebiegow
    # p90 to scenariusz optymistyczny gdzie miesci sie 90% wynikow
    # [p10,p90] tworzy przedzial ufnosci - 80% najbardziej mozliwych scenariuszy

    p10_home, p90_home = (
        float(np.percentile(probs_home, 10)),
        float(np.percentile(probs_home, 90)),
    )
    p10_away, p90_away = (
        float(np.percentile(probs_away, 10)),
        float(np.percentile(probs_away, 90)),
    )

    result = {
        "home_win_prob": round(mean_home, 4),
        "away_win_prob": round(mean_away, 4),
        "home_ci_80": [round(p10_home, 4), round(p90_home, 4)],
        "away_ci_80": [round(p10_away, 4), round(p90_away, 4)],
        "uncertainty_spread": round(p90_home - p10_home, 4),
    }

    return result


def run_predictions_from_server(
    model_dir: str = "models",
    n_simulations: int = 10000,
    seed: int | None = 1,
) -> None:
    model, feature_cols, _ = load_model(model_dir)
    server_data = load_server_data(elo_path=f"{model_dir}/current_elo.json")

    scheduled_matches = server_data["scheduled_matches"]
    missing_by_team = server_data["missing_by_team"]

    if not scheduled_matches:
        print("Brak zaplanowanych meczów (SCHEDULED) na serwerze.")
        return

    for match in scheduled_matches:
        match_id = match["id"]
        home_abbr = resolve_team_abbr(match["home_name"])
        away_abbr = resolve_team_abbr(match["away_name"])

        missing_home = missing_by_team.get(home_abbr, [])
        missing_away = missing_by_team.get(away_abbr, [])

        try:
            feats, covs = build_matchup_features(
                df=server_data["raw_games"],
                current_elo=server_data["current_elo"],
                home_team=home_abbr,
                away_team=away_abbr,
                players_df=server_data["players"],
                missing_home=missing_home,
                missing_away=missing_away,
                match_date=match["match_date"],
            )

            sim_result = run_monte_carlo(
                model=model,
                base_features=feats,
                feature_cols=feature_cols,
                cov_matrices=covs,
                n_simulations=n_simulations,
                seed=seed,
            )

            # Wysyłamy predykcję bezpośrednio do POST /api/v1/predictions
            saved = send_prediction_to_backend(
                match_id=match_id,
                mc_result=sim_result,
                base_features=feats,
                missing_home=missing_home,
                missing_away=missing_away,
            )

            print(
                f"[OK] Mecz #{match_id} ({home_abbr} vs {away_abbr}) "
                f"P(H)={sim_result['home_win_prob']:.2%} "
                f"OUT_H={missing_home}, OUT_A={missing_away} prediction_id={saved['id']}"
            )
        except Exception as e:
            print(f"[BŁĄD] Mecz #{match_id} ({home_abbr} vs {away_abbr}): {e}")


if __name__ == "__main__":
    run_predictions_from_server()
