"""Najprostszy agent testowy B.A.N.K.R.U.T. — obstawia stałą kwotę na „pewniaka” przez WebSocket."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import signal
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

try:
    import websockets
except ImportError:  # pragma: no cover
    websockets = None  # type: ignore[assignment]

LOG = logging.getLogger("simple_agent")

DEFAULT_API_URL = "http://localhost:3000"
DEFAULT_AGENT_NAME = "Simple_Pewniak"
DEFAULT_STAKE = Decimal("10.00")
DEFAULT_MIN_ODDS_DIFF = Decimal("1.00")
DEFAULT_INITIAL_BANKROLL = Decimal("1000.00")


class AgentAuthError(RuntimeError):
    """Serwer odrzucił uwierzytelnienie WebSocket (401)."""


@dataclass(frozen=True)
class BetDecision:
    selection: str
    odds: Decimal
    second_odds: Decimal
    odds_diff: Decimal


@dataclass(frozen=True)
class AgentConfig:
    api_url: str
    agent_id: int | None
    api_key: str
    name: str
    stake: Decimal
    min_odds_diff: Decimal
    initial_bankroll: Decimal
    log_level: str = "INFO"


def parse_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def default_api_key_for_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", name.strip().lower()).strip("_") or "agent"
    return f"simple-key-{slug}"[:100]


def normalize_http_base_url(raw_url: str) -> str:
    parts = urlsplit(raw_url.strip())
    scheme = {"http": "http", "https": "https", "ws": "http", "wss": "https"}.get(parts.scheme.lower())
    if scheme is None or not parts.netloc:
        raise ValueError(f"Niepoprawny adres backendu: {raw_url!r}")
    return urlunsplit((scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def build_ws_url(api_url: str, agent_id: int, api_key: str) -> str:
    parts = urlsplit(normalize_http_base_url(api_url))
    ws_scheme = "wss" if parts.scheme == "https" else "ws"
    query = urlencode({"agent_id": str(agent_id), "api_key": api_key})
    return urlunsplit((ws_scheme, parts.netloc, f"{parts.path.rstrip('/')}/ws/agent", query, ""))


def choose_bet(opportunity: Mapping[str, Any], min_odds_diff: Decimal) -> BetDecision | None:
    """Wybiera najniższy kurs (faworyta), jeśli od kolejnego dzieli go co najmniej `min_odds_diff`."""
    candidates: list[tuple[str, Decimal]] = []
    for selection, key in (("HOME", "odds_home"), ("DRAW", "odds_draw"), ("AWAY", "odds_away")):
        raw = opportunity.get(key)
        if raw is None:
            continue
        odds = parse_decimal(raw)
        if odds is None or odds <= Decimal("1.00"):
            return None
        candidates.append((selection, odds))

    if len(candidates) < 2:
        return None

    candidates.sort(key=lambda item: item[1])
    best_selection, best_odds = candidates[0]
    second_odds = candidates[1][1]
    odds_diff = second_odds - best_odds
    if odds_diff < min_odds_diff:
        return None
    return BetDecision(best_selection, best_odds, second_odds, odds_diff)


def _http_json(method: str, url: str, payload: Mapping[str, Any] | None = None) -> Any:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=15.0) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"HTTP {err.code} dla {method} {url}: {detail}") from err
    except URLError as err:
        raise RuntimeError(f"Błąd połączenia z {url}: {err.reason}") from err


def ensure_agent_id(config: AgentConfig) -> int:
    """Zwraca `agent_id`, wyszukuje istniejącego agenta po nazwie albo rejestruje nowego."""
    if config.agent_id is not None:
        return config.agent_id

    agents_url = f"{normalize_http_base_url(config.api_url)}/api/v1/agents"
    existing = _http_json("GET", agents_url)
    if isinstance(existing, list):
        for agent in existing:
            if isinstance(agent, dict) and agent.get("name") == config.name:
                agent_id = int(agent["id"])
                LOG.info("Znaleziono istniejącego agenta #%d (%s)", agent_id, config.name)
                return agent_id

    created = _http_json(
        "POST",
        agents_url,
        payload={
            "name": config.name,
            "api_key": config.api_key,
            "strategy_description": (
                f"Prosty agent: stała stawka {config.stake:.2f} na pewniaka "
                f"(różnica kursów >= {config.min_odds_diff:.2f})"
            ),
            "initial_bankroll": f"{config.initial_bankroll:.2f}",
        },
    )
    agent_id = int(created["id"])
    LOG.info("Zarejestrowano agenta #%d (%s), kapitał=%s", agent_id, config.name, created.get("current_bankroll"))
    return agent_id


class SimpleFavoriteAgent:
    """Obsługuje zdarzenia WebSocket `/ws/agent` i stawia stałą kwotę na pewniaka."""

    def __init__(self, stake: Decimal, min_odds_diff: Decimal) -> None:
        self.stake = stake
        self.min_odds_diff = min_odds_diff
        self.agent_id: int | None = None
        self.bankroll: Decimal | None = None
        self.in_backtest = False
        self.placed_live: set[int] = set()
        self.placed_backtest: set[int] = set()

    @property
    def _placed(self) -> set[int]:
        return self.placed_backtest if self.in_backtest else self.placed_live

    async def handle_raw_message(self, raw: str, ws: Any) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as err:
            LOG.warning("Niepoprawny JSON z serwera: %s", err)
            return
        if not isinstance(msg, dict):
            return

        event = msg.get("event")
        data = msg.get("data") if isinstance(msg.get("data"), dict) else {}

        if event == "WELCOME":
            if "agent_id" in data:
                self.agent_id = int(data["agent_id"])
            self.bankroll = parse_decimal(data.get("current_bankroll"))
            LOG.info(
                "Połączono jako #%s (%s) | saldo=%s | stawka=%.2f | min_diff=%.2f",
                data.get("agent_id"), data.get("agent_name"), self.bankroll, self.stake, self.min_odds_diff,
            )
        elif event == "MATCH_OPPORTUNITY":
            await self._on_opportunity(data, ws)
        elif event == "BET_RESULT":
            if (bal := parse_decimal(data.get("new_bankroll"))) is not None:
                self.bankroll = bal
            match_id = data.get("match_id")
            message = str(data.get("message", ""))
            if data.get("accepted"):
                LOG.info("[PRZYJĘTO] Mecz #%s | saldo=%s", match_id, self.bankroll)
            else:
                if match_id is not None and "już" not in message.lower():
                    self._placed.discard(int(match_id))
                LOG.warning("[ODRZUCONO] Mecz #%s: %s | saldo=%s", match_id, message, self.bankroll)
        elif event == "MATCH_SETTLED":
            if (bal := parse_decimal(data.get("current_bankroll"))) is not None:
                self.bankroll = bal
            LOG.info(
                "[ROZLICZENIE] Mecz #%s | wynik=%s | kupon=%s | P/L=%s | saldo=%s",
                data.get("match_id"), data.get("winner"), data.get("bet_status"), data.get("profit_loss"), self.bankroll,
            )
        elif event == "BANKROLL":
            if (bal := parse_decimal(data.get("current_bankroll"))) is not None:
                self.bankroll = bal
            LOG.info("[SALDO] bankroll=%s", self.bankroll)
        elif event == "BACKTEST_STARTED":
            self.in_backtest = True
            self.placed_backtest.clear()
            if (bal := parse_decimal(data.get("initial_bankroll"))) is not None:
                self.bankroll = bal
            LOG.info(
                "[BACKTEST #%s START] sezon=%s | sport=%s | mecze=%s | dni=%s",
                data.get("run_id"), data.get("season"), data.get("sport") or "ALL",
                data.get("total_matches"), data.get("total_days"),
            )
        elif event == "BACKTEST_FINISHED":
            self.in_backtest = False
            self.placed_backtest.clear()
            LOG.info(
                "[BACKTEST #%s KONIEC] sezon=%s | rozliczonych=%s",
                data.get("run_id"), data.get("season"), data.get("settled_bets"),
            )
            await ws.send(json.dumps({"action": "GET_BANKROLL"}))
        elif event == "ERROR":
            LOG.error("[BŁĄD SERWERA] %s: %s", data.get("code", "UNKNOWN"), data.get("message", ""))

    async def _on_opportunity(self, data: Mapping[str, Any], ws: Any) -> None:
        if data.get("match_id") is None:
            return
        match_id = int(data["match_id"])
        if match_id in self._placed:
            return

        home, away, sport = data.get("home_name", "?"), data.get("away_name", "?"), data.get("sport", "?")
        decision = choose_bet(data, self.min_odds_diff)
        if decision is None:
            LOG.info(
                "[POMINIĘTO] #%d (%s) %s vs %s | H=%s D=%s A=%s (różnica < %.2f)",
                match_id, sport, home, away, data.get("odds_home"), data.get("odds_draw"), data.get("odds_away"),
                self.min_odds_diff,
            )
            return

        if self.bankroll is not None and self.bankroll < self.stake:
            LOG.warning("[BRAK ŚRODKÓW] #%d %s vs %s | saldo=%s < stawka=%.2f", match_id, home, away, self.bankroll, self.stake)
            return

        payload = {
            "match_id": match_id,
            "selection": decision.selection,
            "stake": f"{self.stake:.2f}",
            "reasoning": (
                f"Pewniak {decision.selection} @ {decision.odds:.2f} "
                f"(drugi kurs {decision.second_odds:.2f}, różnica {decision.odds_diff:.2f} >= {self.min_odds_diff:.2f})"
            ),
        }
        self._placed.add(match_id)
        await ws.send(json.dumps({"action": "PLACE_BET", "payload": payload}))
        LOG.info(
            "[ZAKŁAD] #%d (%s) %s vs %s -> %s @ %.2f (+%.2f) | stawka=%.2f",
            match_id, sport, home, away, decision.selection, decision.odds, decision.odds_diff, self.stake,
        )


async def run_session(ws: Any, agent: SimpleFavoriteAgent, stop_event: asyncio.Event) -> None:
    async def _close_on_stop() -> None:
        await stop_event.wait()
        await ws.close()

    stopper = asyncio.create_task(_close_on_stop())
    try:
        async for raw in ws:
            if stop_event.is_set():
                break
            text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
            await agent.handle_raw_message(text, ws)
    finally:
        stopper.cancel()
        await asyncio.gather(stopper, return_exceptions=True)


def _extract_http_status(error: BaseException) -> int | None:
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", getattr(error, "status_code", None))
    return int(status) if status is not None else None


async def run_forever(
    config: AgentConfig,
    stop_event: asyncio.Event,
    *,
    connect_fn: Callable[[str], Any] | None = None,
    ensure_id_fn: Callable[[AgentConfig], int] = ensure_agent_id,
    min_delay: float = 1.0,
    max_delay: float = 30.0,
) -> None:
    if connect_fn is None:
        if websockets is None:
            raise RuntimeError(
                "Brak biblioteki 'websockets'. Zainstaluj ją: pip install -r agents/simple/requirements.txt"
            )
        connect_fn = websockets.connect

    agent = SimpleFavoriteAgent(stake=config.stake, min_odds_diff=config.min_odds_diff)
    agent_id = config.agent_id
    delay = min_delay

    while not stop_event.is_set():
        try:
            if agent_id is None:
                agent_id = await asyncio.to_thread(ensure_id_fn, config)
            ws_url = build_ws_url(config.api_url, agent_id, config.api_key)
            LOG.info("Łączenie z %s", ws_url.split("?", 1)[0])
            async with connect_fn(ws_url) as ws:
                delay = min_delay
                agent.in_backtest = False
                agent.placed_backtest.clear()
                await run_session(ws, agent, stop_event)
            if not stop_event.is_set():
                LOG.warning("Rozłączono z serwerem. Ponowienie za %.1f s...", delay)
        except Exception as err:
            if stop_event.is_set():
                break
            if _extract_http_status(err) == 401:
                raise AgentAuthError("Odrzucono uwierzytelnienie (401) — sprawdź --agent-id i --api-key.") from err
            LOG.warning("Błąd połączenia (%s). Ponowienie za %.1f s...", err, delay)

        if not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, max_delay)


def _validate_money(raw: str, flag: str, *, allow_zero: bool = False) -> Decimal:
    value = parse_decimal(raw)
    if value is None:
        raise ValueError(f"{flag} musi być liczbą dziesiętną: {raw!r}")
    if (allow_zero and value < 0) or (not allow_zero and value <= 0):
        raise ValueError(f"{flag} musi spełniać warunek {'>= 0' if allow_zero else '> 0'}, otrzymano: {raw}")
    if value.quantize(Decimal("0.01")) != value:
        raise ValueError(f"{flag} może mieć maks. 2 miejsca po przecinku, otrzymano: {raw}")
    return value.quantize(Decimal("0.01"))


def parse_args(argv: Sequence[str] | None = None) -> AgentConfig:
    env = lambda k, default=None: (os.getenv(k) or "").strip() or default  # noqa: E731

    parser = argparse.ArgumentParser(description=__doc__)
    default_agent_id = None
    if raw_id := env("AGENT_ID"):
        try:
            default_agent_id = int(raw_id)
        except ValueError:
            parser.error(f"Zmienna AGENT_ID musi być liczbą całkowitą: {raw_id!r}")

    parser.add_argument("--api-url", default=env("AGENT_API_URL") or env("BACKEND_URL", DEFAULT_API_URL),
                        help=f"Adres backendu (env: AGENT_API_URL / BACKEND_URL, dom. {DEFAULT_API_URL})")
    parser.add_argument("--agent-id", type=int, default=default_agent_id,
                        help="ID istniejącego agenta (env: AGENT_ID; brak = auto-rejestracja)")
    parser.add_argument("--api-key", default=env("AGENT_API_KEY"),
                        help="Klucz API agenta (env: AGENT_API_KEY; dom. wyznaczany z --name)")
    parser.add_argument("--name", default=env("AGENT_NAME", DEFAULT_AGENT_NAME),
                        help=f"Nazwa agenta (env: AGENT_NAME, dom. {DEFAULT_AGENT_NAME})")
    parser.add_argument("--stake", default=env("AGENT_STAKE", f"{DEFAULT_STAKE:.2f}"),
                        help=f"Stała stawka zakładu (env: AGENT_STAKE, dom. {DEFAULT_STAKE:.2f})")
    parser.add_argument("--min-odds-diff", default=env("AGENT_MIN_ODDS_DIFF", f"{DEFAULT_MIN_ODDS_DIFF:.2f}"),
                        help=f"Min. różnica między dwoma najniższymi kursami (env: AGENT_MIN_ODDS_DIFF, dom. {DEFAULT_MIN_ODDS_DIFF:.2f})")
    parser.add_argument("--initial-bankroll", default=env("AGENT_INITIAL_BANKROLL", f"{DEFAULT_INITIAL_BANKROLL:.2f}"),
                        help=f"Kapitał startowy przy rejestracji (env: AGENT_INITIAL_BANKROLL, dom. {DEFAULT_INITIAL_BANKROLL:.2f})")
    parser.add_argument("--log-level", default=env("AGENT_LOG_LEVEL", "INFO").upper(), type=str.upper,
                        choices=("DEBUG", "INFO", "WARNING", "ERROR"), help="Poziom logowania (dom. INFO)")

    ns = parser.parse_args(argv)
    try:
        api_url = normalize_http_base_url(ns.api_url)
        stake = _validate_money(str(ns.stake), "--stake")
        min_odds_diff = _validate_money(str(ns.min_odds_diff), "--min-odds-diff", allow_zero=True)
        initial_bankroll = _validate_money(str(ns.initial_bankroll), "--initial-bankroll")
    except ValueError as err:
        parser.error(str(err))

    name = ns.name.strip()
    if not name or len(name) > 60:
        parser.error("--name musi mieć od 1 do 60 znaków")
    if ns.agent_id is not None and ns.agent_id <= 0:
        parser.error("--agent-id musi być dodatnią liczbą całkowitą")

    api_key = ns.api_key.strip() if ns.api_key else None
    if ns.agent_id is not None and not api_key:
        parser.error("Podanie --agent-id wymaga podania --api-key (lub AGENT_API_KEY)")
    api_key = api_key or default_api_key_for_name(name)
    if len(api_key) > 100:
        parser.error("--api-key może mieć maksymalnie 100 znaków")

    return AgentConfig(api_url, ns.agent_id, api_key, name, stake, min_odds_diff, initial_bankroll, ns.log_level)


async def _run_with_signals(config: AgentConfig) -> None:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed: list[signal.Signals] = []

    def _request_stop(signame: str) -> None:
        if not stop_event.is_set():
            LOG.info("Otrzymano sygnał %s — zamykanie...", signame)
            stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_stop, sig.name)
            installed.append(sig)
        except (NotImplementedError, RuntimeError):
            pass

    try:
        await run_forever(config, stop_event)
    finally:
        for sig in installed:
            loop.remove_signal_handler(sig)


def main(argv: Sequence[str] | None = None) -> int:
    config = parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, config.log_level),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        asyncio.run(_run_with_signals(config))
    except KeyboardInterrupt:
        LOG.info("Przerwano (KeyboardInterrupt)")
    except (AgentAuthError, RuntimeError) as err:
        LOG.error("%s", err)
        return 1
    LOG.info("Agent zakończył pracę")
    return 0


if __name__ == "__main__":
    sys.exit(main())
