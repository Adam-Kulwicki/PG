#!/usr/bin/env python3
"""Pobieranie meczów piłkarskich z endpointu /api/v1/matches opisanego w Swaggerze.

Przykłady:
  python download.py --status FINISHED
  python download.py --status SCHEDULED --output data/raw/scheduled.json
  python download.py --status FINISHED --season 2024-2025 --limit 100

Korzystaj wyłącznie z dozwolonych endpointów i przestrzegaj limitów zapytań serwera.
"""

import argparse
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_BASE_URL = "http://malinka.adamkulwicki.pl:53000"
LOG = logging.getLogger("download")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Pobieranie meczów z podziałem na strony z piłkarskiego API")
    parser.add_argument("--base-url", default=os.getenv("FOOTBALL_API_URL", DEFAULT_BASE_URL))
    parser.add_argument("--sport", default="FOOTBALL")
    parser.add_argument("--status", choices=["FINISHED", "SCHEDULED", "ALL"], default="FINISHED")
    parser.add_argument("--season", help="Opcjonalny filtr sezonu w API, np. 2024-2025")
    parser.add_argument("--date-from", help="Opcjonalna data początkowa w API w formacie RRRR-MM-DD")
    parser.add_argument("--date-to", help="Opcjonalna data końcowa w API w formacie RRRR-MM-DD")
    parser.add_argument("--limit", type=int, default=100, help="Żądana liczba rekordów na stronie (serwer może ją ograniczyć)")
    parser.add_argument("--max-pages", type=int, default=1000, help="Maksymalna liczba stron zabezpieczająca przed nieskończonym pobieraniem")
    parser.add_argument("--pause", type=float, default=0.5, help="Przerwa w sekundach między pobieraniem kolejnych stron")
    parser.add_argument("--output", type=Path, default=Path("data/raw/matches.json"))
    parser.add_argument("--token-env", default="FOOTBALL_API_TOKEN", help="Opcjonalna zmienna środowiskowa z tokenem uwierzytelniającym Bearer")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args()


def make_session(token: str | None = None) -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=4,
        connect=4,
        read=3,
        status=4,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=frozenset(["GET"]),
        respect_retry_after_header=True,
    )
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.headers.update({"Accept": "application/json", "User-Agent": "university-football-model/1.0"})
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def extract_matches(payload: Any) -> list[dict]:
    """Obsługa listy JSON lub typowej odpowiedzi ze stronicowaniem; błąd przy nieznanym schemacie."""
    if isinstance(payload, list):
        result = payload
    elif isinstance(payload, dict):
        result = None
        for key in ("matches", "items", "results", "data"):
            if isinstance(payload.get(key), list):
                result = payload[key]
                break
        if result is None:
            raise ValueError("Nieoczekiwana struktura odpowiedzi; oczekiwano listy lub listy w polu matches/items/results/data")
    else:
        raise ValueError("Nieoczekiwany typ odpowiedzi; oczekiwano tablicy lub obiektu JSON")
    if not all(isinstance(item, dict) for item in result):
        raise ValueError("Odpowiedź zawiera wpisy meczów, które nie są obiektami JSON")
    return result


def fetch_matches(session: requests.Session, base_url: str, filters: dict, limit: int, max_pages: int, pause: float) -> list[dict]:
    url = f"{base_url.rstrip('/')}/api/v1/matches"
    collected: list[dict] = []
    ids_seen: set[str] = set()
    first_page_fingerprint: tuple[str, ...] | None = None
    offset = 0
    for page_number in range(1, max_pages + 1):
        response = session.get(url, params={**filters, "limit": limit, "offset": offset}, timeout=(10, 40))
        response.raise_for_status()
        page = extract_matches(response.json())
        if not page:
            LOG.info("Pusta strona przy offset=%s: zakończono pobieranie stron", offset)
            break

        fingerprint = tuple(str(item.get("id")) for item in page)
        if page_number == 1:
            first_page_fingerprint = fingerprint
        elif fingerprint == first_page_fingerprint:
            raise RuntimeError("API ponownie zwróciło tę samą stronę: być może ignoruje parametr 'offset'. Przerwano, aby uniknąć nieskończonej pętli.")

        fresh = 0
        for match in page:
            match_id = match.get("id")
            if match_id is None:
                raise ValueError("Mecz bez id: nie można wiarygodnie usunąć duplikatów")
            key = str(match_id)
            if key not in ids_seen:
                ids_seen.add(key)
                collected.append(match)
                fresh += 1
        LOG.info("Strona %d: pobrano=%d nowych=%d łącznie=%d offset=%d", page_number, len(page), fresh, len(collected), offset)
        if fresh == 0:
            raise RuntimeError("Pobieranie kolejnej strony nie zwróciło nowych rekordów. Sprawdź obsługę parametru offset przez serwer.")
        # Zwiększ przesunięcie o liczbę rekordów faktycznie zwróconych przez serwer.
        offset += len(page)
        if len(page) < limit:
            # Nie zakładaj końca danych: serwer może ograniczać rozmiar strony poniżej wartości 'limit'.
            LOG.debug("Niepełna strona; sprawdzanie kolejnego przesunięcia w celu potwierdzenia kompletności")
        if page_number < max_pages and pause:
            time.sleep(pause)
    else:
        raise RuntimeError(f"Osiągnięto --max-pages={max_pages}; pobrane dane są niekompletne")
    return collected


def save_json(path: Path, matches: list[dict], meta: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"metadata": meta, "matches": matches}
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
    tmp.replace(path)


def main() -> None:
    args = parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    if args.limit < 1 or args.max_pages < 1 or args.pause < 0:
        raise SystemExit("--limit i --max-pages muszą być dodatnie, a --pause nie może być ujemne")
    filters: dict[str, Any] = {"sport": args.sport}
    if args.status != "ALL":
        filters["status"] = args.status
    if args.season:
        filters["season"] = args.season
    if args.date_from:
        filters["date_from"] = args.date_from
    if args.date_to:
        filters["date_to"] = args.date_to
    if args.base_url.startswith("http://"):
        LOG.warning("API korzysta z nieszyfrowanego HTTP; nie przesyłaj danych uwierzytelniających tym połączeniem")
    token = os.getenv(args.token_env)
    if token and args.base_url.startswith("http://"):
        raise SystemExit("Zablokowano przesłanie tokenu API przez HTTP. Użyj endpointu HTTPS.")
    with make_session(token) as session:
        matches = fetch_matches(session, args.base_url, filters, args.limit, args.max_pages, args.pause)
    meta = {
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "endpoint": f"{args.base_url.rstrip('/')}/api/v1/matches",
        "filters": filters,
        "count": len(matches),
    }
    save_json(args.output, matches, meta)
    LOG.info("Zapisano %d unikalnych meczów w %s", len(matches), args.output)


if __name__ == "__main__":
    main()
