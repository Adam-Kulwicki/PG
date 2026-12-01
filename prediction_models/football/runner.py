#!/usr/bin/env python3
"""Jednorazowe uruchomienie procesu V7: pobranie meczów SCHEDULED przez GET -> prognozowanie V7 -> opcjonalne wysłanie prognoz przez POST.

Tryb próbny bez wysyłania prognoz (domyślny):
    python runner.py --match-id 12345
Publikacja prognoz (wymaga jawnego włączenia):
    PREDICTIONS_API_URL=https://example.com/api/v1/predictions python runner.py --match-id 12345 --publish

Harmonogram (timer systemd lub cron) powinien uruchamiać skrypt okresowo. Skrypt nie działa w nieskończonej pętli.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from download import fetch_matches, make_session, save_json

BASE_URL = os.getenv('FOOTBALL_API_URL', 'http://malinka.adamkulwicki.pl:53000')


def args_parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--api-base', default=BASE_URL, help='Źródłowe API udostępniające GET /api/v1/matches')
    p.add_argument('--model-dir', type=Path, default=Path('models_v7'))
    p.add_argument('--match-id', help='Prognozowanie lub publikacja wyłącznie dla wskazanego identyfikatora meczu w API')
    p.add_argument('--days', type=int, default=7, help='Liczba dni objętych prognozą, domyślnie 7')
    p.add_argument('--publish', action='store_true', help='Wysyłanie prognoz przez POST (domyślnie: tryb próbny bez wysyłania)')
    p.add_argument('--allow-http-post', action='store_true', help='Jawne zezwolenie na nieszyfrowany POST przez HTTP bez danych uwierzytelniających (wyłącznie do testów)')
    p.add_argument('--model-name', default='Football_Hybrid_V7')
    p.add_argument('--pause', type=float, default=0.5, help='Przerwa w sekundach między pobieraniem kolejnych stron przez GET')
    p.add_argument('--max-matches', type=int, default=50, help='Maksymalna liczba wybranych zaplanowanych meczów')
    p.add_argument('--runs-dir', type=Path, default=Path('runs_v7'))
    p.add_argument('--state-file', type=Path, default=Path('runs_v7/published_state.json'))
    return p.parse_args()


def require_models(directory: Path):
    for name in ('catboost.cbm','poisson_models.joblib','metadata.json','finished_snapshot.json'):
        f = directory / name
        if not f.is_file():
            raise FileNotFoundError(f'Brak wymaganego pliku modelu: {f}')


def select_scheduled(matches, now, days, match_id):
    selected = []
    end = now + timedelta(days=days)
    for m in matches:
        if m.get('status') != 'SCHEDULED':
            continue
        if match_id is not None and str(m.get('id')) != str(match_id):
            continue
        dt = pd.to_datetime(m.get('match_date'), utc=True, errors='raise').to_pydatetime()
        if now < dt <= end:
            selected.append(m)
    selected.sort(key=lambda m: (str(m['match_date']), str(m['id'])))
    return selected


def read_state(path):
    if not path.exists():
        return {}
    with path.open(encoding='utf-8') as f:
        state = json.load(f)
    if not isinstance(state, dict):
        raise ValueError(f'Niepoprawny plik stanu: {path}')
    return state


def write_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix+'.tmp')
    with temp.open('w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
    temp.replace(path)


def request_payload(row, model_name):
    probabilities = [float(row['p_home']),float(row['p_draw']),float(row['p_away'])]
    if not all(0 <= p <= 1 for p in probabilities) or abs(sum(probabilities)-1)>1e-6:
        raise ValueError(f"Niepoprawne prawdopodobieństwa 1X2 dla meczu {row['match_id']}")
    try:
        match_id = int(row['match_id'])
    except (ValueError,TypeError) as exc:
        raise ValueError(f"Pole match_id w API musi być liczbą całkowitą; otrzymano {row['match_id']!r}") from exc
    return {
        'match_id':match_id,
        'model_name':model_name,
        'model_version':str(row['model_version']),
        'prob_home':probabilities[0],
        'prob_draw':probabilities[1],
        'prob_away':probabilities[2],
        'extra_metrics':{},
    }


def fingerprint(payload):
    stable = json.dumps(payload, sort_keys=True, separators=(',',':'), allow_nan=False)
    return hashlib.sha256(stable.encode('utf-8')).hexdigest()


def main():
    args = args_parser()
    if args.days < 1 or args.max_matches < 1 or args.pause < 0:
        raise ValueError('days i max-matches muszą być dodatnie, a pause nie może być ujemne')
    require_models(args.model_dir)
    now = datetime.now(timezone.utc)
    args.runs_dir.mkdir(parents=True,exist_ok=True)

    # Pobierz dane źródłowe przez GET. Token nie jest przesyłany przez nieszyfrowane HTTP.
    source_token = os.getenv('FOOTBALL_API_TOKEN')
    if source_token and args.api_base.startswith('http://'):
        raise ValueError('Nie wolno przesyłać FOOTBALL_API_TOKEN przez nieszyfrowane HTTP')
    with make_session(source_token) as session:
        matches = fetch_matches(session, args.api_base,
                                {'sport':'FOOTBALL','status':'SCHEDULED'},
                                limit=100,max_pages=1000,pause=args.pause)
    selected = select_scheduled(matches,now,args.days,args.match_id)
    if not selected:
        print('Brak pasujących nadchodzących meczów ze statusem SCHEDULED; brak zadań do wykonania.')
        return
    if len(selected) > args.max_matches:
        raise RuntimeError(f'Liczba meczów ({len(selected)}) przekracza --max-matches={args.max_matches}; '
                           'ogranicz zakres za pomocą --days lub --match-id albo świadomie zwiększ --max-matches')

    # Osobne pliki ze znacznikiem czasu pozwalają dokładnie sprawdzić, jakie dane zostały wysłane.
    stamp = now.strftime('%Y%m%dT%H%M%SZ')
    suffix = f'_{args.match_id}' if args.match_id else ''
    scheduled_path = args.runs_dir / f'scheduled_{stamp}{suffix}.json'
    predictions_path = args.runs_dir / f'predictions_{stamp}{suffix}.csv'
    if scheduled_path.exists() or predictions_path.exists():
        raise FileExistsError('Plik wynikowy uruchomienia już istnieje; spróbuj ponownie po zmianie znacznika czasu')
    save_json(scheduled_path,selected,{'source':args.api_base,'downloaded_at_utc':now.isoformat(),
                                      'status':'SCHEDULED','count':len(selected)})

    # Istniejący interfejs wiersza poleceń V7 oblicza prawdopodobieństwa bez ponownego trenowania modeli.
    command=[sys.executable,str(Path(__file__).with_name('predict_v7.py')),
             '--scheduled-json',str(scheduled_path),
             '--model-dir',str(args.model_dir),
             '--output',str(predictions_path)]
    print(f'Uruchamianie prognozowania V7 dla {len(selected)} meczów...',flush=True)
    subprocess.run(command,check=True)
    predictions = pd.read_csv(predictions_path,dtype={'match_id':str})
    if len(predictions)!=len(selected):
        raise RuntimeError('Liczba prognoz jest niezgodna z liczbą zaplanowanych meczów')

    payloads=[request_payload(row,args.model_name) for _,row in predictions.iterrows()]
    print(f'Wygenerowano {len(payloads)} prognoz, plik: {predictions_path}')

    # Domyślny tryb nie zmienia danych w API i nie wysyła żadnych żądań POST.
    if not args.publish:
        for item in payloads[:5]:
            print('TRYB PRÓBNY — dane żądania POST:',json.dumps(item,ensure_ascii=False))
        if len(payloads)>5:
            print(f'... oraz {len(payloads)-5} pozostałych zestawów danych do wysłania')
        print('Nic nie wysłano. Po sprawdzeniu identyfikatorów meczów dodaj --publish, aby włączyć wysyłanie przez POST.')
        return

    prediction_url = os.getenv('PREDICTIONS_API_URL')
    if not prediction_url or not prediction_url.startswith(('https://','http://')):
        raise ValueError('Aby użyć --publish, ustaw PREDICTIONS_API_URL na poprawny adres endpointu POST obsługującego HTTP(S).')
    token = os.getenv('PREDICTIONS_API_TOKEN')
    if prediction_url.startswith('http://'):
        if token:
            raise ValueError('Zablokowano przesłanie PREDICTIONS_API_TOKEN przez HTTP; użyj HTTPS.')
        if not args.allow_http_post:
            raise ValueError('Adres docelowy korzysta z nieszyfrowanego HTTP: dodaj --allow-http-post wyłącznie na potrzeby dozwolonych testów lub użyj HTTPS.')
        print('OSTRZEŻENIE: dane prognoz zostaną przesłane bez szyfrowania.')
    headers={'Accept':'application/json'}
    if token:
        headers['Authorization']=f'Bearer {token}'
    state=read_state(args.state_file)
    sent=skipped=0
    with requests.Session() as session:
        for payload in payloads:
            key=f"{payload['model_name']}:{payload['model_version']}:{payload['match_id']}"
            digest=fingerprint(payload)
            if state.get(key)==digest:
                skipped+=1
                continue
            response=session.post(prediction_url,json=payload,headers=headers,timeout=(10,30))
            response.raise_for_status()
            state[key]=digest
            write_state(args.state_file,state)
            sent+=1
            print(f"Przyjęto żądanie POST: match_id={payload['match_id']} status={response.status_code}")
    print(f'Zakończono: wysłano={sent}, pominięto bez zmian={skipped}')


if __name__=='__main__':
    try:
        main()
    except (requests.RequestException, subprocess.CalledProcessError, ValueError,
            RuntimeError, FileNotFoundError, FileExistsError) as exc:
        print(f'BŁĄD: {exc}',file=sys.stderr)
        sys.exit(1)
