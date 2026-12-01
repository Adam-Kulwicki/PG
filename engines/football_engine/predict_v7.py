#!/usr/bin/env python3
"""Tworzenie prognoz przedmeczowych 1X2 i dokładnych wyników.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from scipy.stats import poisson

import train_models_v5 as v5
from v7_common import (FEATURES, check_feature_compatibility, iso_now,
                       load_json_records, records_to_features, sanitize_scheduled,
                       save_json, sha256, validate_snapshot)


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scheduled-json', type=Path, default=Path('data/raw/scheduled.json'))
    p.add_argument('--model-dir', type=Path, default=Path('models_v7'))
    p.add_argument('--output', type=Path, default=Path('predictions_v7/upcoming.csv'))
    p.add_argument('--as-of', default=None, help='Czas prognozy w UTC, domyślnie bieżący czas')
    p.add_argument('--top-scores', type=int, default=5)
    return p.parse_args()


def top_scores(lh: float, la: float, rho: float, count: int) -> list[dict]:
    # Adaptacyjna siatka o skończonym rozmiarze przybliża ogony rozkładu Poissona;
    # prawdopodobieństwa wyników są bezwarunkowe (bez ponownej normalizacji k najlepszych).
    max_goals = int(max(10, poisson.ppf(0.999999, lh), poisson.ppf(0.999999, la)))
    max_goals = min(max_goals, 120)
    h = np.arange(max_goals+1, dtype=int)
    a = np.arange(max_goals+1, dtype=int)
    mass = poisson.pmf(h, lh)[:,None] * poisson.pmf(a, la)[None,:]
    gh, ga = np.meshgrid(h,a,indexing='ij')
    rho_arr = v5.dc_tau(gh.flatten(),ga.flatten(),np.full(gh.size,lh),np.full(gh.size,la),rho).reshape(gh.shape)
    mass *= rho_arr
    if (mass < 0).any():
        raise ValueError('Niepoprawne prawdopodobieństwa DC')
    ranked = np.argsort(mass,axis=None)[::-1][:count]
    return [{'score':f'{int(gh.flat[j])}:{int(ga.flat[j])}', 'probability':round(float(mass.flat[j]),6)} for j in ranked]


def main():
    args = cli()
    if args.top_scores < 1:
        raise SystemExit('--top-scores musi wynosić co najmniej 1')
    mdir = args.model_dir
    with (mdir/'metadata.json').open(encoding='utf-8') as f:
        meta = json.load(f)
    check_feature_compatibility(meta['features'], FEATURES)
    spath = mdir/'finished_snapshot.json'
    if sha256(spath) != meta['snapshot_sha256']:
        raise RuntimeError('Niezgodna suma kontrolna kopii danych historycznych; wstrzymano prognozowanie')
    history = load_json_records(spath)
    train_cutoff = pd.Timestamp(meta['cutoff_utc']).tz_convert('UTC')
    validate_snapshot(history, train_cutoff)
    as_of = pd.Timestamp(args.as_of) if args.as_of else pd.Timestamp.now(tz='UTC')
    if as_of.tzinfo is None:
        raise SystemExit('--as-of musi zawierać strefę czasową')
    as_of = as_of.tz_convert('UTC')
    if as_of < train_cutoff:
        raise ValueError('Czas prognozy nie może poprzedzać granicznego czasu danych treningowych')
    if (as_of-train_cutoff).total_seconds() > 7*86400:
        print('OSTRZEŻENIE: kopia danych treningowych ma ponad 7 dni; historie drużyn mogą być nieaktualne.')
    scheduled = sanitize_scheduled(load_json_records(args.scheduled_json),as_of,{str(m['id']) for m in history})
    if not scheduled:
        print('Nie znaleziono przyszłych zaplanowanych meczów; nie zapisano prognoz')
        return
    data = records_to_features(history+scheduled,meta['history_size'],meta['h2h_half_life'])
    wanted_ids={str(m['id']) for m in scheduled}
    target=data.loc[data['match_id'].astype(str).isin(wanted_ids)].copy()
    if len(target)!=len(scheduled):
        raise ValueError('Podczas tworzenia cech pominięto co najmniej jeden zaplanowany mecz')
    target=target.sort_values(['match_date','match_id']).reset_index(drop=True)

    cat=CatBoostClassifier()
    cat.load_model(str(mdir/'catboost.cbm'))
    goal_models=joblib.load(mdir/'poisson_models.joblib') # Wyłącznie zaufane lokalne pliki modeli.
    cp=v5.temperature(v5.cat_proba(cat,target),float(meta['cat_temperature']))
    lh,la=v5.expected_goals(goal_models,target)
    rho=float(meta['dc_rho'])
    lower,upper=v5.dc_bounds(lh,la)
    if not lower <= rho <= upper:
        print(f'OSTRZEŻENIE: rho={rho:.5f} jest niepoprawne dla niektórych prognozowanych intensywności bramek; ograniczono do [{lower:.5f},{upper:.5f}]')
        rho=float(np.clip(rho,lower,upper))
    dp=v5.dc_proba(lh,la,rho)
    weight=float(meta['hybrid_dc_weight'])
    hp=v5.normalized((1-weight)*cp+weight*dp)
    out=[]
    prediction_time=iso_now()
    for idx,(_,row) in enumerate(target.iterrows()):
        item={
            'match_id':str(row['match_id']), 'competition_name':str(row['competition_name']),
            'season':str(row['season']), 'match_date_utc':row['match_date'].isoformat(),
            'home_team':str(row['home_name']), 'away_team':str(row['away_name']),
            'predicted_at_utc':prediction_time, 'training_cutoff_utc':meta['cutoff_utc'],
            'model_version':meta['version'],
            'lambda_home':round(float(lh[idx]),6), 'lambda_away':round(float(la[idx]),6),
            'rho_used':rho, 'elo_available':bool(np.isfinite(row['home_elo']) and np.isfinite(row['away_elo'])),
            'cat_home':float(cp[idx,0]),'cat_draw':float(cp[idx,1]),'cat_away':float(cp[idx,2]),
            'dc_home':float(dp[idx,0]),'dc_draw':float(dp[idx,1]),'dc_away':float(dp[idx,2]),
            'p_home':float(hp[idx,0]), 'p_draw':float(hp[idx,1]),'p_away':float(hp[idx,2]),
            'most_likely_outcome':v5.CLASSES[int(hp[idx].argmax())],
            'top_scores_dc':json.dumps(top_scores(float(lh[idx]),float(la[idx]),rho,args.top_scores),ensure_ascii=False),
        }
        out.append(item)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    output=pd.DataFrame(out)
    if args.output.exists():
        raise FileExistsError(f'{args.output} już istnieje; wybierz nową nazwę pliku dla niezmiennej prognozy')
    output.to_csv(args.output,index=False)
    print(output[['match_date_utc','home_team','away_team','p_home','p_draw','p_away','elo_available']].to_string(index=False,float_format=lambda x:f'{x:.3f}'))
    print(f'Zapisano {len(out)} prognoz w {args.output}')
    if not output.elo_available.all():
        print('OSTRZEŻENIE: w niektórych zaplanowanych meczach brakuje Elo; sprawdź je przed wykorzystaniem prognoz')


if __name__=='__main__':
    main()
