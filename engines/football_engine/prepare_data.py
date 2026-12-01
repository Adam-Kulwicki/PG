#!/usr/bin/env python3
"""Normalizacja meczów z piłkarskiego API i kontrola kompletności danych.

Pliki wynikowe:
  data/processed/matches.parquet       # metadane, wyniki, Elo sprzed meczu
  data/processed/match_stats.parquet   # statystyki pomeczowe (nie są cechami przedmeczowymi)
  data/processed/training_base.parquet # wyłącznie bezpieczne cechy przedmeczowe i etykiety
  data/processed/quality_report.json  # liczebności i braki danych

Ten skrypt celowo nie oblicza cech z ruchomego okna ani nie trenuje modelu.
"""

import argparse
import json
import logging
from pathlib import Path

import pandas as pd

LOG = logging.getLogger("prepare_data")
STATS = ("xg", "shots", "shots_on_target", "corners", "fouls", "yellow_cards", "red_cards")
ELO = ("home_elo", "away_elo", "elo_diff", "home_rank", "away_rank", "clubelo_prob_home", "clubelo_prob_draw", "clubelo_prob_away")
MATCH_FIELDS = ("id", "sport", "competition_name", "season", "match_date", "status", "home_participant_id", "away_participant_id", "home_name", "away_name", "home_score", "away_score", "winner", "odds_home", "odds_draw", "odds_away")


def args_parse() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Czyszczenie i walidacja pobranych meczów piłkarskich")
    p.add_argument("--input", type=Path, default=Path("data/raw/matches.json"))
    p.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    return p.parse_args()


def read_matches(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict) and isinstance(data.get("matches"), list):
        records = data["matches"]
    else:
        raise ValueError("Dane wejściowe powinny być listą JSON lub obiektem {'matches': [...], 'metadata': ...}")
    if not all(isinstance(r, dict) for r in records):
        raise ValueError("Dane wejściowe zawierają rekord, który nie jest obiektem JSON")
    return records


def value_as_number(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(float("nan"), index=frame.index, dtype="float64")
    return pd.to_numeric(frame[column], errors="coerce")


def prepare(records: list[dict]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    if not records:
        raise ValueError("Nie pobrano żadnych meczów")
    raw = pd.json_normalize(records, sep=".")
    if "id" not in raw.columns:
        raise ValueError("Rekordy meczów nie zawierają pola 'id'")
    if raw["id"].isna().any():
        raise ValueError("Co najmniej jeden rekord nie ma id")
    duplicate_count = int(raw.duplicated(subset=["id"]).sum())
    if duplicate_count:
        LOG.warning("Znaleziono %d powtórzonych identyfikatorów meczów; zachowano ostatni rekord", duplicate_count)
        raw = raw.drop_duplicates(subset=["id"], keep="last").copy()

    matches = pd.DataFrame(index=raw.index)
    for col in MATCH_FIELDS:
        matches[col] = raw[col] if col in raw.columns else None
    matches = matches.rename(columns={"id": "match_id"})
    # Daty z API mogą zawierać znaczniki ISO, ułamki sekund lub samą datę RRRR-MM-DD.
    # Osobne parsowanie każdej daty zapobiega błędom rozpoznawania formatu przez pandas.
    matches["match_date"] = matches["match_date"].map(
        lambda value: pd.to_datetime(value, errors="coerce", utc=True)
    )
    invalid_dates = matches["match_date"].isna()
    invalid_date_rows = [
        {
            "match_id": str(raw.loc[idx, "id"]),
            "match_date_raw": (None if pd.isna(raw.loc[idx, "match_date"])
                               else str(raw.loc[idx, "match_date"])),
            "competition_name": str(raw.loc[idx, "competition_name"])
                if "competition_name" in raw.columns else None,
            "season": str(raw.loc[idx, "season"]) if "season" in raw.columns else None,
        }
        for idx in matches.index[invalid_dates]
    ]
    if invalid_date_rows:
        LOG.warning(
            "%d meczów ma brakujące lub niepoprawne daty; zapisano je do weryfikacji "
            "i wykluczono z przetworzonych zbiorów danych", len(invalid_date_rows)
        )
        matches = matches.loc[~invalid_dates].copy()
        raw = raw.loc[~invalid_dates].copy()
    if matches.empty:
        raise ValueError("Nie pozostały żadne mecze z poprawnymi datami")
    for col in ("home_score", "away_score", "home_participant_id", "away_participant_id", "odds_home", "odds_draw", "odds_away"):
        matches[col] = pd.to_numeric(matches[col], errors="coerce")
    for col in ELO:
        matches[col] = value_as_number(raw, f"match_details.pre_match_elo.{col}")
    matches["round"] = raw.get("match_details.round", pd.Series(None, index=raw.index))
    matches["ht_home"] = value_as_number(raw, "match_details.ht_home")
    matches["ht_away"] = value_as_number(raw, "match_details.ht_away")

    finished = matches["status"].eq("FINISHED")
    valid_goals = matches["home_score"].notna() & matches["away_score"].notna()
    invalid_finished = int((finished & ~valid_goals).sum())
    if invalid_finished:
        LOG.warning("%d meczów ze statusem FINISHED nie ma wyników i zostanie wykluczonych z training_base", invalid_finished)
    negative_scores = int(((matches["home_score"] < 0) | (matches["away_score"] < 0)).sum())
    if negative_scores:
        raise ValueError(f"Znaleziono {negative_scores} meczów z ujemną liczbą bramek")
    scheduled_with_scores = int(((~finished) & valid_goals).sum())
    if scheduled_with_scores:
        LOG.warning("%d meczów o statusie innym niż FINISHED ma wyniki; sprawdź spójność statusów", scheduled_with_scores)
    matches["derived_result"] = pd.Series(pd.NA, index=matches.index, dtype="string")
    eligible = finished & valid_goals
    matches.loc[eligible & (matches["home_score"] > matches["away_score"]), "derived_result"] = "HOME"
    matches.loc[eligible & (matches["home_score"] == matches["away_score"]), "derived_result"] = "DRAW"
    matches.loc[eligible & (matches["home_score"] < matches["away_score"]), "derived_result"] = "AWAY"
    mismatch = int((eligible & matches["winner"].notna() & (matches["winner"] != matches["derived_result"])).sum())
    if mismatch:
        LOG.warning("%d etykiet zwycięzcy jest niezgodnych z wynikami; do treningu użyto derived_result", mismatch)

    stats = pd.DataFrame({"match_id": matches["match_id"], "match_date": matches["match_date"], "status": matches["status"]}, index=raw.index)
    for side in ("home", "away"):
        for field in STATS:
            stats[f"{side}_{field}"] = value_as_number(raw, f"match_details.{side}_stats.{field}")
    # Nie zastępuj braków danych zerami: brak obserwacji nie oznacza braku zdarzeń.
    matches = matches.sort_values(["match_date", "match_id"], kind="stable").reset_index(drop=True)
    stats = stats.sort_values(["match_date", "match_id"], kind="stable").reset_index(drop=True)

    # Ten plik zawiera wyłącznie cechy przedmeczowe oraz wartości docelowe do oceny.
    # Dalsze tworzenie cech może dodać statystyki z ruchomego okna na podstawie wcześniejszych wierszy match_stats.
    base_fields = ["match_id", "match_date", "competition_name", "season", "home_participant_id", "away_participant_id", "home_name", "away_name", "home_elo", "away_elo", "elo_diff", "home_rank", "away_rank", "clubelo_prob_home", "clubelo_prob_draw", "clubelo_prob_away", "home_score", "away_score", "derived_result"]
    train = matches.loc[matches["derived_result"].notna(), base_fields].copy()

    stats_fields = [f"{side}_{field}" for side in ("home", "away") for field in STATS]
    report = {
        "rows_received": len(records),
        "unique_matches": len(matches),
        "duplicates_dropped": duplicate_count,
        "invalid_date_count": len(invalid_date_rows),
        "invalid_date_rows": invalid_date_rows,
        "finished_matches": int(finished.sum()),
        "training_rows": len(train),
        "finished_missing_score": invalid_finished,
        "non_finished_with_score": scheduled_with_scores,
        "winner_mismatch": mismatch,
        "matches_per_season": {str(k): int(v) for k, v in matches["season"].fillna("UNKNOWN").value_counts().sort_index().items()},
        "matches_per_competition": {str(k): int(v) for k, v in matches["competition_name"].fillna("UNKNOWN").value_counts().sort_index().items()},
        "missing_in_finished_percent": {
            col: round(100 * float(stats.loc[stats["status"].eq("FINISHED"), col].isna().mean()), 2)
            if stats["status"].eq("FINISHED").any() else None
            for col in stats_fields
        },
        "missing_pre_match_elo_percent": {
            col: round(100 * float(matches[col].isna().mean()), 2) for col in ("home_elo", "away_elo", "elo_diff")
        },
    }
    return matches, stats, train, report


def main() -> None:
    args = args_parse()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    records = read_matches(args.input)
    matches, stats, train, report = prepare(records)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    matches.to_parquet(args.output_dir / "matches.parquet", index=False)
    stats.to_parquet(args.output_dir / "match_stats.parquet", index=False)
    train.to_parquet(args.output_dir / "training_base.parquet", index=False)
    if report["invalid_date_rows"]:
        (args.output_dir / "invalid_dates.json").write_text(
            json.dumps(report["invalid_date_rows"], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    (args.output_dir / "quality_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOG.info("Zapisano %d meczów i %d wierszy treningowych", len(matches), len(train))
    LOG.info("Zapisano raport jakości w %s", args.output_dir / "quality_report.json")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
