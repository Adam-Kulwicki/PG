#!/usr/bin/env python3
"""Trenowanie i utrwalanie globalnych modeli V7: CatBoost + Poisson/Dixon-Coles.

Przykład:
  python3 train_production_v7.py --finished-json data/raw/matches.json --output-dir models_v7

Nie dobiera wagi modelu hybrydowego na podstawie przyszłego sezonu oceny.
Waga i temperatura CatBoost są jawnymi, ustalonymi parametrami konfiguracji.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

import train_models_v5 as v5
from v7_common import (FEATURES, filter_finished, iso_now, load_json_records,
                       records_to_features, save_json, sha256)


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--finished-json', type=Path, default=Path('data/raw/matches.json'))
    p.add_argument('--output-dir', type=Path, default=Path('models_v7'))
    p.add_argument('--cutoff', default=None, help='Graniczny czas dostępności informacji w UTC w formacie ISO8601; domyślnie bieżący czas UTC')
    p.add_argument('--inner-season', default=None, help='Zakończony sezon używany do wcześniejszego zatrzymania treningu i wyznaczenia rho, np. 2025-2026')
    p.add_argument('--iterations', type=int, default=1200)
    p.add_argument('--history-size', type=int, default=30)
    p.add_argument('--h2h-half-life', type=float, default=365.)
    p.add_argument('--hybrid-dc-weight', type=float, default=0.20)
    p.add_argument('--cat-temperature', type=float, default=1.0)
    return p.parse_args()


def main():
    args = cli()
    if not 0 <= args.hybrid_dc_weight <= 1:
        raise SystemExit('--hybrid-dc-weight musi mieścić się w przedziale od 0 do 1')
    if args.cat_temperature <= 0 or args.iterations < 1:
        raise SystemExit('Temperatura i liczba iteracji muszą być dodatnie')
    cutoff = pd.Timestamp(args.cutoff) if args.cutoff else pd.Timestamp.now(tz='UTC')
    if cutoff.tzinfo is None:
        raise SystemExit('--cutoff musi zawierać strefę czasową, np. 2026-11-30T20:00:00Z')
    cutoff = cutoff.tz_convert('UTC')
    raw = load_json_records(args.finished_json)
    history = filter_finished(raw, cutoff)
    frame = records_to_features(history, args.history_size, args.h2h_half_life)
    train = frame[frame['result'].isin(v5.CLASSES)].copy()
    train[['home_goals', 'away_goals']] = train[['home_goals', 'away_goals']].apply(pd.to_numeric, errors='raise')
    if train['result'].nunique() != 3:
        raise ValueError('Historia treningowa musi zawierać wszystkie 3 klasy wyników')
    if len(train) != len(history):
        raise ValueError('Historia treningowa zawiera rekordy bez wartości docelowych')
    train['year'] = pd.to_numeric(train['season'].str[:4], errors='raise').astype(int)
    # Ostatni zakończony sezon rozpoczyna się w roku poprzedzającym sezon trwający w chwili granicznej.
    current_season_start = cutoff.year if cutoff.month >= 7 else cutoff.year - 1
    completed_years = sorted(int(y) for y in train['year'].unique() if y < current_season_start)
    if args.inner_season:
        inner_year = int(args.inner_season[:4])
    elif completed_years:
        inner_year = completed_years[-1]
    else:
        raise ValueError('Brak zakończonego sezonu do walidacji wewnętrznej')
    early = train.loc[train['year'] < inner_year]
    inner = train.loc[train['year'] == inner_year]
    if len(early) < 500 or len(inner) < 100:
        raise ValueError(f'Za mało danych do walidacji wewnętrznej: wcześniejsze={len(early)}, walidacyjne={len(inner)}')
    if early['result'].nunique() < 3 or inner['result'].nunique() < 3:
        raise ValueError('W podziale na trening i walidację wewnętrzną brakuje jednej z klas')
    print(f'Kopia danych treningowych: {len(train)} meczów, {train.competition_name.nunique()} rozgrywek')
    if train.competition_name.nunique() < 5:
        print('OSTRZEŻENIE: kopia danych zawiera mniej niż pięć lig. Sprawdź API lub źródło przed interpretacją wyników.')
    print(f'Walidacja wewnętrzna: {inner_year}/{inner_year+1}, wcześniejsze={len(early)} walidacyjne={len(inner)}')

    cat_inner = v5.fit_cat(early, args.iterations, eval_frame=inner)
    best_iter = max(1, int(cat_inner.best_iteration_) + 1)
    cat = v5.fit_cat(train, best_iter)

    # Dopasuj rho do prognoz spoza próby treningowej z modeli Poissona wytrenowanych na wcześniejszych danych.
    early_goal_models = v5.fit_goal_models(early)
    inner_lh, inner_la = v5.expected_goals(early_goal_models, inner)
    rho = v5.fit_rho(inner['home_goals'].to_numpy(int), inner['away_goals'].to_numpy(int), inner_lh, inner_la)
    goal_models = v5.fit_goal_models(train)
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    cat.save_model(str(output / 'catboost.cbm'))
    joblib.dump(goal_models, output / 'poisson_models.joblib')
    snapshot_path = output / 'finished_snapshot.json'
    save_json(snapshot_path, {'metadata': {'cutoff_utc': cutoff.isoformat(), 'count': len(history)}, 'matches': history})
    manifest = {
        'version': 'v7-global', 'built_at_utc': iso_now(), 'cutoff_utc': cutoff.isoformat(),
        'n_matches': int(len(train)), 'n_competitions': int(train.competition_name.nunique()),
        'league_counts': {str(k): int(v) for k,v in train.competition_name.value_counts().items()},
        'inner_season': f'{inner_year}-{inner_year+1}', 'cat_iterations': best_iter,
        'dc_rho': float(rho), 'cat_temperature': float(args.cat_temperature),
        'hybrid_dc_weight': float(args.hybrid_dc_weight),
        'features': FEATURES, 'history_size': args.history_size,
        'h2h_half_life': args.h2h_half_life,
        'snapshot_sha256': sha256(snapshot_path),
        'notes': ['Należy zweryfikować dostępność historycznego Elo przed rozpoczęciem meczu.',
                  'Waga modelu hybrydowego jest stałym parametrem konfiguracji, a nie oszacowaniem z nowego testu.',
                  'Modele, metadane i kopia danych tworzą jeden wersjonowany pakiet.']
    }
    save_json(output / 'metadata.json', manifest)
    print(json.dumps({k: manifest[k] for k in ('n_matches','n_competitions','inner_season','cat_iterations','dc_rho','hybrid_dc_weight')},indent=2))
    print(f'Zapisano pakiet V7 w {output}')


if __name__ == '__main__':
    main()
