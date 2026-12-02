# Simple Agent (`agents/simple`)

Najprostszy agent obstawiający do testowania backendu **B.A.N.K.R.U.T.** (tryb live oraz backtest przez WebSocket `/ws/agent`).

## Strategia („Pewniak”)

Dla każdej okazji `MATCH_OPPORTUNITY` agent:
1. Zbiera dostępne kursy meczu (`HOME`, `AWAY` oraz opcjonalnie `DRAW` dla piłki nożnej).
2. Wybiera wynik o **najniższym kursie** (faworyta) i liczy jego przewagę kursową nad drugim najniższym kursem: `second_odds - best_odds`.
   - Dla rynków 2-drogowych (`BASKETBALL`, `TENNIS`, `CS2`) to po prostu `|odds_home - odds_away|`.
   - Dla rynku 3-drogowego (`FOOTBALL`) chroni to przed stawianiem na faworyta, gdy kurs na remis jest bardzo blisko.
3. Jeśli różnica jest co najmniej równa `--min-odds-diff` (domyślnie `1.00`) i saldo wystarcza na stawkę, wysyła `PLACE_BET` za stałą kwotę `--stake` (domyślnie `10.00`).

Agent obsługuje też zdarzenia `WELCOME`, `BET_RESULT`, `MATCH_SETTLED`, `BANKROLL`, `BACKTEST_STARTED`, `BACKTEST_FINISHED` (po backteście odświeża saldo produkcyjne przez `GET_BANKROLL`), automatyczne ponawianie połączenia oraz czyste zamykanie po `SIGINT`/`SIGTERM`.

## Szybkie uruchomienie

```bash
cd agents/simple
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python agent.py
```

Bez podania `--agent-id` agent sprawdzi `GET /api/v1/agents` — jeśli agent o nazwie `--name` (domyślnie `Simple_Pewniak`) już istnieje, użyje jego `id`, a jeśli nie, zarejestruje go przez `POST /api/v1/agents`.

### Przykłady

Połączenie z innym adresem backendu i własnymi parametrami:
```bash
.venv/bin/python agent.py \
  --api-url http://localhost:3000 \
  --name Simple_Pewniak \
  --stake 10.00 \
  --min-odds-diff 1.50
```

Podpięcie do wcześniej zarejestrowanego agenta:
```bash
.venv/bin/python agent.py \
  --api-url http://localhost:3000 \
  --agent-id 1 \
  --api-key moj_klucz_api
```

## Konfiguracja (CLI / zmienne środowiskowe)

| Flaga CLI | Zmienna środowiskowa | Domyślnie | Opis |
| :--- | :--- | :--- | :--- |
| `--api-url` | `AGENT_API_URL` / `BACKEND_URL` | `http://localhost:3000` | Bazowy adres HTTP/WS backendu |
| `--agent-id` | `AGENT_ID` | *(auto)* | ID istniejącego agenta (wymaga `--api-key`) |
| `--api-key` | `AGENT_API_KEY` | `simple-key-<name>` | Klucz API do `/ws/agent` i rejestracji |
| `--name` | `AGENT_NAME` | `Simple_Pewniak` | Nazwa agenta przy automatycznej rejestracji |
| `--stake` | `AGENT_STAKE` | `10.00` | Stała stawka zakładu (`> 0`, maks. 2 miejsca po przecinku) |
| `--min-odds-diff` | `AGENT_MIN_ODDS_DIFF` | `1.00` | Minimalna różnica między dwoma najniższymi kursami |
| `--initial-bankroll` | `AGENT_INITIAL_BANKROLL` | `1000.00` | Kapitał początkowy przy rejestracji nowego agenta |
| `--log-level` | `AGENT_LOG_LEVEL` | `INFO` | Poziom logowania (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
