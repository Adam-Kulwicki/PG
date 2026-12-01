"""Wspólne przetwarzanie danych wejściowych z ochroną przed wyciekiem informacji dla uczelnianego silnika piłkarskiego V7.
Pliki features_extended.py i prepare_data.py z istniejącego projektu muszą znajdować się obok tego pliku.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from prepare_data import prepare, read_matches
from features_extended import make_features
from train_models_v5 import CATEGORICAL, NUMERIC, FEATURES


def load_json_records(path: Path) -> list[dict]:
    return read_matches(path)


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def records_to_features(records: list[dict], history_size: int = 30, h2h_half_life: float = 365.0) -> pd.DataFrame:
    matches, stats, _, _ = prepare(records)
    features = make_features(matches, stats, history_size=history_size, h2h_half_life=h2h_half_life)
    return cast_features(features)


def cast_features(frame: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in FEATURES if c not in frame.columns]
    if missing:
        raise ValueError(f'Brakujące cechy treningowe: {missing[:15]}')
    frame = frame.copy()
    for c in CATEGORICAL:
        frame[c] = frame[c].fillna('UNKNOWN').astype(str)
    frame[NUMERIC] = frame[NUMERIC].apply(pd.to_numeric, errors='coerce')
    frame['match_date'] = pd.to_datetime(frame['match_date'], utc=True, errors='raise')
    return frame


def filter_finished(records: list[dict], cutoff: pd.Timestamp) -> list[dict]:
    """Używaj wyłącznie zakończonych meczów rozegranych przed granicznym czasem dostępności informacji."""
    kept = []
    seen = set()
    for match in records:
        if match.get('status') != 'FINISHED':
            continue
        if match.get('home_score') is None or match.get('away_score') is None:
            raise ValueError(f"Mecz FINISHED {match.get('id')} nie ma końcowego wyniku")
        dt = pd.to_datetime(match.get('match_date'), utc=True, errors='raise')
        if dt >= cutoff:
            continue
        key = str(match.get('id'))
        if not key or key == 'None' or key in seen:
            raise ValueError(f'Brakujący lub powtórzony identyfikator zakończonego meczu: {key}')
        seen.add(key)
        kept.append(match)
    if not kept:
        raise ValueError('Brak zakończonych meczów przed czasem granicznym')
    return kept


def validate_snapshot(snapshot: list[dict], cutoff: pd.Timestamp) -> None:
    if not snapshot:
        raise ValueError('Pusta kopia danych treningowych')
    for m in snapshot:
        if m.get('status') != 'FINISHED':
            raise ValueError('Kopia danych treningowych zawiera rekordy o statusie innym niż FINISHED')
        if pd.to_datetime(m['match_date'], utc=True) >= cutoff:
            raise ValueError('Kopia danych treningowych zawiera mecz z chwili granicznej lub późniejszy')


def sanitize_scheduled(records: list[dict], cutoff: pd.Timestamp, history_ids: set[str]) -> list[dict]:
    """Odrzucaj rozpoczęte mecze; usuwaj wyniki i statystyki, nawet jeśli API je zwróciło."""
    result = []
    seen = set()
    for raw in records:
        if raw.get('status') != 'SCHEDULED':
            continue
        dt = pd.to_datetime(raw.get('match_date'), utc=True, errors='raise')
        if dt <= cutoff:
            continue
        key = str(raw.get('id'))
        if not key or key == 'None' or key in history_ids or key in seen:
            raise ValueError(f'Niepoprawny lub powtórzony identyfikator zaplanowanego meczu: {key}')
        seen.add(key)
        m = dict(raw)
        m['home_score'] = None
        m['away_score'] = None
        m['winner'] = None
        details = dict(m.get('match_details') or {})
        for field in ('home_stats', 'away_stats', 'ht_home', 'ht_away'):
            details.pop(field, None)
        m['match_details'] = details
        result.append(m)
    return result


def save_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False, default=str)
    tmp.replace(path)


def check_feature_compatibility(expected: list[str], actual: list[str]) -> None:
    if expected != actual:
        raise RuntimeError('Schemat cech modelu jest niezgodny z lokalnym kodem treningowym; użyj zgodnej wersji kodu.')
