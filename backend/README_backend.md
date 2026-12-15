# B.A.N.K.R.U.T. — Backend (`Rust / Axum`)

Centralny serwis backendowy napisany w języku **Rust** (`axum` + `sqlx` + `tokio`), odpowiadający za przechowywanie i synchronizację danych sportowych dla 5 dyscyplin (`FOOTBALL`, `BASKETBALL`, `TENNIS`, `CS2`, `HOCKEY`), konta ludzkich typerów (rejestracja/logowanie **Argon2id + JWT** z wylogowaniem i dezaktywacją tokenów), przyjmowanie prognoz z silników predykcyjnych, automatyczną wycenę kursów `MARKET_AVG`, transakcyjną giełdę zakładów, rozgrywkę w czasie rzeczywistym przez WebSocket oraz izolowany backtesting historycznych sezonów.

---

## Spis treści

1. [Co jest już zrobione](#1-co-jest-już-zrobione)
2. [Diagramy architektury i przepływów](#2-diagramy-architektury-i-przepływów)
3. [Struktura katalogu `backend/`](#3-struktura-katalogu-backend)
4. [Wszystkie endpointy REST API](#4-wszystkie-endpointy-rest-api)
5. [Protokół WebSocket (`/ws/agent`)](#5-protokół-websocket-wsagent)
6. [Zmienne środowiskowe](#6-zmienne-środowiskowe)
7. [Uruchamianie i walidacja kodu](#7-uruchamianie-i-walidacja-kodu)
8. [Dalszy plan rozwoju (Roadmap & TODO)](#8-dalszy-plan-rozwoju-roadmap--todo)

---

## 1. Co jest już zrobione

### Baza danych i migracje (`migrations/`)
* **Schemat PostgreSQL 16** uruchamiany automatycznie przy starcie przez `sqlx::migrate!` (czysty schemat bez danych testowych/seeda — dane meczowe pobiera warstwa ETL, agentów tworzy się przez `POST /api/v1/agents`, a ludzkich typerów przez `POST /api/v1/auth/register`):
  * `202611010001_init_sports_core.sql` — tabele `competitions`, `participants`, `matches`, `match_odds`, indeksy po `(status, match_date)`, `(competition_id, season)` oraz indeks `GIN` na kolumnie `JSONB match_details`.
  * `202611010002_init_predictions.sql` — tabele `prediction_models` oraz `predictions` z unikalnością jednej prognozy na parę `(match_id, model_id)`.
  * `202611010003_init_agents_bets.sql` — tabele `agents` (`CHECK (current_bankroll >= 0.00)`) oraz `bets` (maksymalnie jeden zakład agenta na jeden mecz).
  * `202611260001_add_cs2_sport.sql` — rozszerzenie ograniczeń `CHECK (sport IN (...))` w tabelach `competitions`, `participants` i `prediction_models` o dyscyplinę `CS2`.
  * `202611290001_init_users_and_user_bets.sql` — tabele `users` (unikalne case-insensitive indeksy `LOWER(username)` i `LOWER(email)`, `password_hash`, `role` w `('USER', 'ADMIN')`, `token_version`, `initial_bankroll`, `current_bankroll`), `revoked_tokens` (dezaktywowane `jti` z `expires_at`) oraz `user_bets` (`UNIQUE (user_id, match_id)`).
  * `202611300001_init_nba_players_and_injuries.sql` — tabele `nba_player_season_stats` (`UNIQUE (season, nba_player_id)` — 10 metryk zaawansowanych zawodników z `leaguedashplayerstats` pod `prepare_data.py`) oraz `nba_player_injuries` (`UNIQUE (team_short_code, player_name)` — bieżący snapshot kontuzji i zawieszeń NBA z publicznego API ESPN).
  * `202612150001_add_hockey_sport.sql` — rozszerzenie ograniczeń `CHECK (sport IN (...))` w tabelach `competitions`, `participants` i `prediction_models` o dyscyplinę `HOCKEY` oraz dodanie indeksu GIN `idx_matches_external_ids_gin` na `matches(external_ids)`.

### Warstwa ETL / Ingest (`src/ingest/`)
* **Cykliczny harmonogram w tle** (`spawn_scheduler`) uruchamiany przy starcie serwera (sterowany przez `INGEST_ENABLED` oraz `INGEST_INTERVAL_MINUTES`, min. 1 min), synchronizujący kolejno `["football", "basketball", "tennis", "cs2", "hockey"]` — dane historyczne pobierane są raz na dyscyplinę (do pierwszego udanego importu), a awaria jednego źródła nie blokuje pozostałych. Możliwe jest również ręczne wyzwalanie przez REST API.
* **Wspólna obsługa HTTP, normalizacja i zapis (`src/ingest/mod.rs`):**
  * `fetch_text` (ponawianie zapytań po `429 Too Many Requests` — do 3 razy po 60 s) oraz `fetch_text_with_timeout` (własny limit czasu i ponawianie z rosnącym opóźnieniem przy timeoutcie, błędzie połączenia, `429` i `5xx`).
  * Wspólna normalizacja etykiet sezonów (`normalize_season_label`, `short_season_label`, `full_season_label`).
  * Dwuetapowa deduplikacja i bezstratne scalanie w `store_matches`:
    * **Krok A:** dopasowanie w obrębie `competition_id` po parach `{klucz: wartość}` w `external_ids` (`@>` JSONB).
    * **Krok B:** dopasowanie po parze drużyn i oknie ±36 h (dla NBA przy różnicy północy USA/UTC przesunięcie o +23 h i okno ±12 h; symetryczne dopasowanie z automatycznym odwracaniem stron `flip_details_sides` dla koszykówki na terenie neutralnym oraz CS2; ochrona przed scalaniem różnych spotkań przy konfliktujących `external_ids` lub rozbieżnych wynikach).
    * Wybór dokładniejszego czasu `match_date` (godzina różna od `00:00:00` UTC wygrywa z samą datą, `utcDate` z Football-Data.org ma pierwszeństwo przed CSV, a dla NBA czas UTC z `cdn.nba.com` — w tym mecze o `00:00:00Z` = 19:00 EST — nie jest cofany przez północ z `teamgamelogs`), bezstratne scalanie `MatchDetails::Football` (wynik HT, kolejka, `FootballTeamStats` i `FootballPreMatchElo`), `MatchDetails::Basketball` (kwarty z `todaysScoreboard`, `game_date`, `is_neutral_site`, `season_type` oraz statystyki `home_stats`/`away_stats` ze `stats.nba.com`) oraz `MatchDetails::Cs2` (preferencja map z wynikami rundowymi z Kaggle CSV oraz składów popartych `player_stats`), ochrona statusu `FINISHED` przed cofnięciem (z dopuszczeniem wzbogacenia `match_details`) oraz fallback `INSERT ... ON CONFLICT DO UPDATE`.
* **Piłka nożna — Top 5 lig Europy (`src/ingest/football/`):** obsługa lig `PL`, `PD`, `BL1`, `SA`, `FL1` (`INGEST_FOOTBALL_LEAGUES`) z trzema trybami sterowanymi przez `INGEST_FOOTBALL_SOURCE` (`auto`, `football_data_uk`, `football_data`):
  * **`football-data.co.uk` (`football_data_uk.rs`):** historia i bieżący sezon CSV (`E0`, `SP1`, `D1`, `I1`, `F1`; obsługa dat 4-cyfrowych `DD/MM/YYYY` oraz starszych 2-cyfrowych `DD/MM/YY`) wraz ze statystykami meczowymi (`xG`, strzały, strzały celne, rożne, faule, kartki, wynik HT) oraz terminarz `fixtures.csv` jako fallback bez klucza API (lub w trybie `football_data_uk`).
  * **Football-Data.org v4 (`football/mod.rs`):** opcjonalne uzupełnienie bieżącego sezonu o oficjalne `utcDate`, numery kolejek i statusy `LIVE`/`POSTPONED`/`CANCELLED`.
  * **`clubelo.com` + archiwum `EloRatings.csv` (`clubelo.rs`, `clubelo_archive.rs`):** przedmeczowe ratingi Elo z dnia `D - 1` (wyciągane z osadzonego JSON-a Vega-Lite `datasets` na `clubelo.com/{slug}` przeciwko *data leakage*), aktualne rankingi ze strony głównej (`eloData`) oraz prawdopodobieństwa `1/X/2` ze strony `/Fixtures` dla meczów `SCHEDULED` (`INGEST_FOOTBALL_CLUBELO_ENABLED`). Dla starszych meczów historycznych, których nie obejmuje wykres live, moduł leniwie ładuje archiwum `EloRatings.csv` (`xgabora/Club-Football-Match-Data` z mirrorem na HuggingFace, atomowy cache `data/clubelo_elo_ratings.csv`, zakres `[2015-01-01, 2025-06-01]` bez estymacji *provisional*) i automatycznie kalibruje offset ligi per kraj jako medianę różnic `elo_live - elo_arch` w oknie `[2023-01-01, 2025-06-01]` (z fallbackiem z PostgreSQL przy `< 20` próbkach). Automatycznie dogrywa brakujące wartości także dla meczów częściowo uzupełnionych (`home_elo` lub `away_elo` równe `NULL`) bez nadpisywania istniejącego Elo live archiwum.
  * Kanoniczna normalizacja nazw drużyn (z dopasowaniem aliasów i kompaktowym ASCII) oraz slugów ClubElo dla wszystkich 5 lig (`teams.rs`, sezony 2014/15–2025/26).
* **Koszykówka (`src/ingest/basketball/`):** pełna integracja NBA **bez żadnych kluczy API** (wspólny zakres historii od `INGEST_NBA_START_SEASON` aż do bieżącego sezonu) + opcjonalna Euroliga:
  * **`stats.nba.com` (`nba_stats.rs`):** `teamgamelogs` (`Base` + `Advanced` dla `Regular Season` i `Playoffs`, łączenie po `(GAME_ID, TEAM_ID)` do 30 metryk `BasketballTeamStats`, wykrywanie dogrywki `MIN > 50.0`, kalendarzowa data USA `game_date`, wykrywanie terenu neutralnego `is_neutral_site`, normalizacja `"LA Clippers"` → `"Los Angeles Clippers"`) oraz **`leaguedashplayerstats`** (`Advanced`, `PerGame` — 10 metryk zawodników: `PLAYER_ID`, `PLAYER_NAME`, `TEAM_ABBREVIATION`, `GP`, `MIN`, `OFF_RATING`, `DEF_RATING`, `NET_RATING`, `PIE`, `USG_PCT` zapisywanych do `nba_player_season_stats`). Konfigurowalne: `NBA_STATS_TIMEOUT_SECS` (dom. 90 s / min. 10 s), `NBA_STATS_DELAY_MS` (dom. 1500 ms), proxy `NBA_API_PROXY`, retry `3 s / 10 s / 30 s`, dekompresja `gzip`/`deflate`/`brotli`.
  * **NBA CDN (`nba_cdn.rs`):** publiczne, bezkluczowe pliki JSON na `cdn.nba.com` z tym samym `nba_game_id` co `teamgamelogs` (deterministyczne scalanie w Kroku A `store_matches`):
    * `scheduleLeagueV2.json` — pełny terminarz bieżącego sezonu (`SCHEDULED`, `LIVE`, `FINISHED`, `POSTPONED`/`CANCELLED`), dokładny `gameDateTimeUTC`, kalendarzowa data USA `game_date`, oficjalna flaga `isNeutral`, obsługa meczów TBD (`teamId == 0`) i filtrowanie prefiksów `002`/`004`.
    * `todaysScoreboard_00.json` — aktualne statusy `LIVE` oraz punkty w poszczególnych kwartach i dogrywkach (`quarters`, `overtime`).
  * **ESPN NBA Injuries (`espn_injuries.rs`):** publiczne API `site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries` (sterowane przez `INGEST_NBA_INJURIES_ENABLED`), atomowo podmieniające bieżący snapshot w `nba_player_injuries` z normalizacją statusów (`OUT`, `SUSPENSION`, `DOUBTFUL`, `QUESTIONABLE`, `DAY_TO_DAY`, `PROBABLE`), dat bez sekund oraz 6 niestandardowych kodów ESPN (`GS`→`GSW`, `NO`→`NOP`, `NY`→`NYK`, `SA`→`SAS`, `UTAH`→`UTA`, `WSH`→`WAS`).
  * **Opcjonalna Euroliga z TheSportsDB** (`THESPORTSDB_EUROLEAGUE_ID`).
* **Tenis (`src/ingest/tennis.rs`):** archiwalne pliki CSV z mirrora **`Aneeshers/tennis-sackmann-archive`** (ATP/WTA, pomijanie walkowerów `W/O` i `DEF`, rozkładanie rund drabinki na kolejne dni wg `draw_size`, deterministyczne losowanie strony `home`/`away` na podstawie FNV-1a przeciwko *data leakage*) + bieżące drabinki z **ESPN Scoreboard API** (wyłącznie single, pomijanie zawodników `TBD` i zakończonych meczów bez rozstrzygnięcia).
* **Counter-Strike 2 (`src/ingest/cs2/`):** hybryda dwóch niezależnych źródeł (błąd jednego nie blokuje drugiego):
  * **PandaScore Free (`pandascore.rs`):** terminarz (`/csgo/matches/upcoming`), mecze `LIVE` (`/csgo/matches/running`), wyniki z ostatnich 14 dni (`/csgo/matches/past` z zakresem ISO 8601 `Z`, do 10 stron × 100 rekordów), mapowanie walkowera bez zwycięzcy na `CANCELLED` (zwrot `VOID` w rozliczeniu) oraz pobieranie składów turniejowych z `https://api.pandascore.co/tournaments/{id}/rosters` (do 20 turniejów na cykl).
  * **Kaggle CSV (`ektarr/counter-strike-pro-matches`, `cs2_tier1_games.csv`, `kaggle_csv.rs`):** historia i wzbogacanie meczów o dokładne rundy map (`is_total == false`), wynik serii, 5-osobowe składy i statystyki graczy (`kills`, `deaths`, `assists`, `adr`, `kast`, `kddiff` z wierszy `is_total == true`). Przy podanym `KAGGLE_API_TOKEN` automatycznie sprawdza `currentVersionNumber` przez Kaggle REST API i pobiera plik (obsługa czystego CSV oraz archiwum ZIP) do lokalnego cache `data/cs2_games.csv` (+ `data/cs2_games.csv.version`) wyłącznie przy zmianie wersji lub braku pliku; bez tokenu potrafi wczytać ręcznie umieszczony plik `data/cs2_games.csv` podczas importu z `history=true`.
  * Normalizacja aliasów drużyn CS2 (`teams.rs`, np. `NaVi` → `Natus Vincere`, `VP` → `Virtus.pro`) oraz symetryczne, bezstratne scalanie `MatchDetails::Cs2` w `store_matches`.
* **Hokej na lodzie — NHL (`src/ingest/hockey/`):** pełna integracja NHL **bez kluczy API** z publicznego `https://api-web.nhle.com/v1/schedule/{YYYY-MM-DD}`:
  * Iteracja tygodniowa po `nextStartDate` (zero duplikatów, automatyczna obsługa historycznych sezonów od `INGEST_NHL_START_SEASON`, w tym sezonów pandemicznych 2019–2020 i 2020–2021, filtrowanie `gameType` `2` Regular Season + `3` Playoffs, pomijanie Preseason i `TBD`).
  * Zapis końcowych bramek (rynek `12` Moneyline z OT/SO), `outcome_type` (`"REG"` / `"OT"` / `"SO"`), lokalnej daty ligowej `game_date` pod `DAYS_REST`/`IS_B2B`, `season_type`, `is_neutral_site` oraz `external_ids: {"nhl_game_id": <int>}`.
  * Normalizacja kodów i nazw drużyn (`teams.rs`): rozdzielenie historycznej franczyzy `ARI` (`Arizona Coyotes`) od `UTA` (`Utah Mammoth`, ujednolicenie `"Utah Hockey Club"` → `"Utah Mammoth"`).

### Giełda zakładów, kursy, rozliczenia i backtester (`src/domain/`)
* **Wyliczanie kursów (`odds.rs`):** automatyczne przeliczanie prawdopodobieństw na kursy bukmacherskie `MARKET_AVG` z konfigurowalną marżą `BOOKMAKER_MARGIN` (domyślnie `0.05`, wzór $O = \frac{1}{p(1 + m)}$, zaokrąglenie do 2 miejsc i przycinanie do `[1.01, 100.00]`, rynek `1X2` dla piłki nożnej oraz `12` z `odds_draw = null` dla koszykówki, tenisa, CS2 i hokeja) przy każdym `POST /api/v1/predictions` — zarówno dla meczów `SCHEDULED`, jak i `FINISHED` (pod backtester).
* **Transakcyjne przyjmowanie zakładów ACID (`betting_exchange.rs`):**
  * Wspólna logika walidacji (`Selection`, `validate_stake`, `check_bettable`, `expected_value`) dla agentów AI (`place_bet` → `bets`) i ludzkich typerów (`place_user_bet` → `user_bets`).
  * Blokada wiersza portfela (`SELECT ... FOR UPDATE`), serializująca równoległe zakłady jednego gracza/agenta, oraz `FOR SHARE OF m` na meczu.
  * Walidacja stawki (`> 0`, maks. 2 miejsca po przecinku, wystarczające saldo), statusu meczu (`SCHEDULED` i przed czasem rozpoczęcia), aktywności konta (`is_active = TRUE`), braku duplikatu zakładu oraz dostępności kursu `MARKET_AVG`.
  * Wyliczanie wartości oczekiwanej `EV = prob * odds - 1` (4 miejsca po przecinku) na podstawie średniej (`AVG`) z predykcji wszystkich modeli dla danego meczu oraz zamrożenie kursu `odds_taken`.
* **Rozliczanie kuponów (`settlement.rs`):** wyzwalane przez `POST /api/v1/simulation/settle` rozliczanie wszystkich `PENDING` zakładów zarówno agentów AI (`settle_matches` → `bets` + powiadomienia `MATCH_SETTLED` na WebSocket), jak i ludzkich typerów (`settle_user_matches` → `user_bets`) dla meczów `FINISHED` i `CANCELLED` (`WON`, `LOST`, `VOID` ze zwrotem stawki) — każdy mecz w osobnej transakcji ACID (`FOR UPDATE` po `agent_id`/`user_id` ograniczające ryzyko deadlocków).
* **Silnik Backtestingu („Wehikuł czasu” — `backtester.rs`):** odtwarza historyczne sezony dzień po dniu (grupowanie po dacie UTC) na w pełni izolowanych, wirtualnych portfelach w pamięci serwera (`BacktestStore`, bez modyfikowania produkcyjnych tabel `agents`, `bets`, `users` i `user_bets`). Przy starcie rozsyła `BACKTEST_STARTED` i początkowe salda `BANKROLL` aktywnym agentom, następnie dla każdego dnia otwiera okno zakładów, rozsyła `MATCH_OPPORTUNITY` bez wyniku, zbiera zakłady przez `bet_window_ms`, natychmiast rozlicza wirtualne kupony (`MATCH_SETTLED`) i zapisuje raport przebiegu (`leaderboard`, kupony z `match_date` i `bankroll_after`). Posiada zabezpieczenie przed równoległym uruchomieniem (`AtomicBool` + RAII guard → `409 Conflict`).

### Konta użytkowników, uwierzytelnianie i autoryzacja (`src/auth/`, `src/api/auth.rs`, `src/api/users.rs`)
* **Hashowanie haseł Argon2id (`src/auth/password.rs`):** hasła zapisywane wyłącznie jako ciąg PHC `$argon2id$...` z indywidualną, losową 128-bitową solą (`OsRng`); hashowanie i weryfikacja wykonywane zawsze w `tokio::task::spawn_blocking`, z dummy-weryfikacją dla nieistniejących loginów (ochrona przed enumeracją kont po czasie odpowiedzi).
* **Tokeny JWT `HS256` i natychmiastowa dezaktywacja (`src/auth/jwt.rs`, `src/auth/extractor.rs`):**
  * Każdy token zawiera `sub`, unikalny 128-bitowy `jti`, `username`, `role`, `token_version`, `iat` oraz `exp` (domyślny TTL `JWT_TTL_HOURS=24`).
  * Wylogowanie (`POST /api/v1/auth/logout`) natychmiast wpisuje `jti` do tabeli `revoked_tokens` (i sprząta wygasłe wpisy `expires_at <= NOW()`).
  * Zmiana hasła (`POST /api/v1/auth/change-password`) podbija `token_version`, unieważniając wszystkie dotychczasowe tokeny tego użytkownika.
  * Extractor `AuthUser` w jednym zapytaniu SQL weryfikuje istnienie konta, `is_active`, aktualny `role`, `token_version` oraz brak `jti` w `revoked_tokens`; extractor `AdminUser` wymaga dodatkowo roli `ADMIN` (`403 FORBIDDEN`, stosowany na `GET /api/v1/users/{id}/bets`).
* **Konta typerów i ranking:** rejestracja nadaje kapitał początkowy wyłącznie po stronie serwera (`USER_INITIAL_BANKROLL`), model bazodanowy `User` nigdy nie jest serializowany do JSON/OpenAPI, a publiczny ranking (`GET /api/v1/users/leaderboard`) nie ujawnia adresów `email`.

### Warstwa REST API, WebSocket i logowanie (`src/api/`, `src/ws/`, `src/config.rs`)
* Kompletny router REST pod `/api/v1` (w tym `/auth/*`, `/users/*`, paginacja i zakres dat w `GET /api/v1/matches`), diagnostyka `/health` oraz interaktywna dokumentacja **Swagger UI** pod `/docs` (z przyciskiem **Authorize** pod `bearer_auth` JWT) i specyfikacja OpenAPI 3 pod `/api-docs/openapi.json` (`utoipa` + `utoipa-swagger-ui`).
* Hub WebSocket pod `/ws/agent` oparty o `tokio::sync::broadcast` (bufor 1024 wiadomości), uwierzytelnianie przed upgrade'em (`401 Unauthorized` przy złym `agent_id`/`api_key` lub nieaktywnym koncie), obsługę komend `PLACE_BET` i `GET_BANKROLL` (z uwzględnieniem wirtualnych portfeli podczas aktywnego backtestu) oraz mechanizm **Late Joiners** (`src/ws/session.rs` – wysyłanie zaległych okazji meczowych po nawiązaniu połączenia).
* Jednolita obsługa błędów `AppError` (`src/error.rs`) mapowana na odpowiedzi JSON `{"error": "...", "code": "..."}` wraz z mapowaniem kolizji unikalności PostgreSQL (`23505`) na `409 Conflict` / `409 BET_REJECTED`.
* **Logowanie (`tracing` + `tracing-appender`):** kolorowy formatter `ColoredLogFormatter` (`INFO` zielony, `WARN` żółty, `ERROR` czerwony, `DEBUG` cyjan, `TRACE` magenta) dla `stdout` (`LOG_COLOR`, dom. `true`) oraz opcjonalnego zapisu do dziennych plików `backend.log.YYYY-MM-DD` z rotacją (`LOG_TO_FILE`, `LOG_FILE_COLOR` dom. `true` pod `tail -f`, `LOG_DIR`, `LOG_MAX_FILES`), poziom sterowany przez `RUST_LOG`.

### Testy i CI/CD
* Zestaw **73 testów** w 12 plikach w `tests/`: `auth.rs`, `backtester.rs`, `betting_exchange.rs`, `openapi.rs`, `predictions.rs`, `settlement.rs`, `ingest_football.rs`, `ingest_basketball.rs`, `ingest_tennis.rs`, `ingest_cs2.rs`, `ingest_hockey.rs`, `logging.rs` oraz **12 plików `tests/fixtures/`** (`nba_base_sample.json`, `nba_advanced_sample.json`, `nba_schedule_sample.json`, `nba_scoreboard_sample.json`, `nba_player_stats_sample.json`, `espn_nba_injuries_sample.json`, `football_data_uk_e0_sample.csv`, `clubelo_team_page_sample.html`, `clubelo_home_and_fixtures_sample.html`, `clubelo_archive_sample.csv`, `cs2_kaggle_sample.csv`, `nhl_schedule_sample.json`) — obejmujący m.in. Argon2id, walidację danych rejestracji, JWT (`jti`, `token_version`, wygaśnięcie, weryfikacja `HS256`), `football-data.co.uk`, `clubelo.com` (`D - 1` i kalibrację archiwum `EloRatings.csv`), `stats.nba.com` (`teamgamelogs` i `leaguedashplayerstats`), `cdn.nba.com` (`scheduleLeagueV2` i `todaysScoreboard`), ESPN NBA injuries, TheSportsDB, Sackmanna, ESPN Tennis, Kaggle CS2 CSV (raw + ZIP + filtr roku), PandaScore, publiczne API NHL (`REG`/`OT`/`SO`, normalizację `ARI`/`UTA`), konfigurację roku startowego, deduplikację/scalanie, wyliczanie kursów, walidację stawek, wirtualne portfele backtestera, rotację logów i pełny kontrakt OpenAPI (wraz z asercjami nieujawniania `api_key`, `password_hash`, `token_version` i `email` w rankingu).
* Workflow GitHub Actions:
  * `.github/workflows/backend-check.yml` (`pull_request` na `dev`/`prod` oraz `workflow_call`): `cargo fmt --all -- --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test --locked`.
  * `.github/workflows/backend-build.yml` (`push` na `dev`/`prod`): wywołuje `backend-check.yml`, buduje natywne obrazy Multi-Arch (`linux/amd64`, `linux/arm64`) oraz scala manifest w `ghcr.io` pod tagi `:dev`, `:prod` i `:latest` dla `prod`.

---

## 2. Diagramy architektury i przepływów

### Schemat relacyjny bazy danych (użytkownicy, tokeny, agenci AI i giełda zakładów)

```mermaid
erDiagram
    users ||--o{ user_bets : places
    users ||--o{ revoked_tokens : revokes
    matches ||--o{ user_bets : receives
    agents ||--o{ bets : places
    matches ||--o{ bets : receives
    matches ||--o{ match_odds : has_odds

    users {
        int id PK
        varchar username "UNIQUE case-insensitive"
        varchar email "UNIQUE case-insensitive"
        text password_hash "Argon2id PHC"
        varchar role "USER lub ADMIN"
        int token_version
        decimal initial_bankroll
        decimal current_bankroll
        boolean is_active
        timestamptz last_login_at
    }
    revoked_tokens {
        varchar jti PK
        int user_id FK
        timestamptz expires_at
        timestamptz revoked_at
    }
    user_bets {
        int id PK
        int user_id FK
        int match_id FK
        varchar bet_selection
        decimal stake
        decimal odds_taken
        varchar status
        decimal profit_loss
    }
    agents {
        int id PK
        varchar name "UNIQUE"
        varchar api_key "UNIQUE"
        decimal initial_bankroll
        decimal current_bankroll
        boolean is_active
    }
    bets {
        int id PK
        int agent_id FK
        int match_id FK
        varchar bet_selection
        decimal stake
        decimal odds_taken
        varchar status
        decimal profit_loss
    }
    matches {
        int id PK
        varchar status
        timestamptz match_date
        varchar winner
    }
    match_odds {
        int id PK
        int match_id FK
        varchar bookmaker "MARKET_AVG"
        decimal odds_home
        decimal odds_draw
        decimal odds_away
    }
```

### Przepływ uwierzytelniania, ról (`AuthUser`/`AdminUser`) i dezaktywacji tokenów

```mermaid
sequenceDiagram
    participant C as Klient / Frontend / Swagger
    participant API as Axum (/api/v1/auth i /users)
    participant Pool as Tokio spawn_blocking
    participant DB as PostgreSQL

    C->>API: POST /api/v1/auth/login (identifier, password)
    API->>DB: SELECT * FROM users WHERE LOWER(username)=... OR LOWER(email)=...
    DB-->>API: User (lub None)
    API->>Pool: Argon2id verify (lub dummy-hash dla None)
    Pool-->>API: Poprawne / Błędne
    alt Poprawne hasło i is_active=TRUE
        API->>DB: UPDATE users SET last_login_at = NOW()
        API-->>C: 200 OK { access_token (jti, token_version), user }
    else Błędne dane
        API-->>C: 401 UNAUTHORIZED
    end

    C->>API: GET /api/v1/users/{id}/bets + Authorization Bearer
    API->>API: decode_token (HS256, exp, jti)
    API->>DB: SELECT user + EXISTS(revoked_tokens WHERE jti=$2)
    alt Token unieważniony lub zły token_version
        API-->>C: 401 UNAUTHORIZED
    else Konto nieaktywne lub rola != ADMIN
        API-->>C: 403 FORBIDDEN
    else Rola ADMIN
        API-->>C: 200 OK [UserBet...]
    end

    C->>API: POST /api/v1/auth/logout + Authorization Bearer
    API->>DB: INSERT revoked_tokens (jti) + DELETE wygasłych wpisów
    API-->>C: 204 No Content
```

### Dwie ścieżki obstawiania i wspólna domena giełdy ACID

```mermaid
flowchart LR
    WS["Agent AI (WebSocket /ws/agent: PLACE_BET)"]
    REST["Typer (REST POST /api/v1/users/me/bets + JWT)"]
    VAL["Wspólna walidacja (Selection, validate_stake, check_bettable, EV)"]
    AB["Transakcja ACID (agents + bets / BacktestStore)"]
    UB["Transakcja ACID (users + user_bets)"]
    SET["Rozliczanie (/api/v1/simulation/settle: resolve_outcome, payout)"]
    LB_A["Ranking Agentów (/api/v1/agents/leaderboard)"]
    LB_U["Ranking Typerów (/api/v1/users/leaderboard)"]

    WS --> VAL
    REST --> VAL
    VAL --> AB
    VAL --> UB
    AB --> SET
    UB --> SET
    SET --> LB_A
    SET --> LB_U
```

---

## 3. Struktura katalogu `backend/`

```text
backend/
├── Cargo.toml                  # Zależności (axum 0.8, sqlx 0.9.1, argon2, jsonwebtoken, tokio, rust_decimal, reqwest, zip, tracing-appender, utoipa)
├── Cargo.lock                  # Zamrożone wersje zależności
├── .dockerignore               # Wykluczenia kontekstu budowania obrazu Docker
├── Dockerfile                  # Wieloetapowy obraz produkcyjny (rust:1-slim-bookworm -> debian:bookworm-slim)
├── README_backend.md           # Ten dokument
├── migrations/                 # Migracje SQLx wykonywane automatycznie przy starcie
│   ├── 202611010001_init_sports_core.sql
│   ├── 202611010002_init_predictions.sql
│   ├── 202611010003_init_agents_bets.sql
│   ├── 202611260001_add_cs2_sport.sql
│   ├── 202611290001_init_users_and_user_bets.sql
│   ├── 202611300001_init_nba_players_and_injuries.sql
│   └── 202612150001_add_hockey_sport.sql
├── tests/                      # Testy jednostkowe i domenowe (cargo test)
│   ├── fixtures/
│   │   ├── clubelo_archive_sample.csv
│   │   ├── clubelo_home_and_fixtures_sample.html
│   │   ├── clubelo_team_page_sample.html
│   │   ├── cs2_kaggle_sample.csv
│   │   ├── espn_nba_injuries_sample.json
│   │   ├── football_data_uk_e0_sample.csv
│   │   ├── nba_advanced_sample.json
│   │   ├── nba_base_sample.json
│   │   ├── nba_player_stats_sample.json
│   │   ├── nba_schedule_sample.json
│   │   ├── nba_scoreboard_sample.json
│   │   └── nhl_schedule_sample.json
│   ├── auth.rs
│   ├── backtester.rs
│   ├── betting_exchange.rs
│   ├── ingest_basketball.rs
│   ├── ingest_cs2.rs
│   ├── ingest_football.rs
│   ├── ingest_hockey.rs
│   ├── ingest_tennis.rs
│   ├── logging.rs
│   ├── openapi.rs
│   ├── predictions.rs
│   └── settlement.rs
└── src/
    ├── lib.rs                  # Publiczny interfejs biblioteki dla binarki i testów
    ├── main.rs                 # Punkt wejścia: logowanie, baza, migracje, scheduler ingestu, Axum
    ├── config.rs               # Konfiguracja ze zmiennych środowiskowych (Config, LogConfig, JWT/Bankroll)
    ├── state.rs                # AppState (PgPool, Config, http_client, nba_stats_client, ws_tx, BacktestStore)
    ├── error.rs                # Globalny enum AppError -> odpowiedzi HTTP JSON + mapowanie błędów SQL 23505
    ├── auth/
    │   ├── mod.rs              # Eksport modułu uwierzytelniania
    │   ├── password.rs         # Walidacja username/email/hasła + Argon2id w spawn_blocking + dummy-hash
    │   ├── jwt.rs              # UserRole, Claims (sub, jti, token_version), encode_token/decode_token HS256
    │   └── extractor.rs        # Extractory Axum AuthUser (sprawdzenie DB + revoked_tokens) i AdminUser
    ├── models/
    │   ├── mod.rs
    │   ├── basketball.rs       # NbaPlayerStatsDto, NbaPlayerInjuryDto
    │   ├── match_model.rs      # Match, MatchOdds, MatchWithDetailsDto, MatchDetails i statystyki 5 sportów
    │   ├── participant.rs      # Competition, Participant
    │   ├── prediction.rs       # PredictionModel, Prediction, CreatePredictionDto
    │   ├── bet.rs              # Agent, Bet
    │   └── user.rs             # User (wewnętrzny), UserProfileDto, UserBet, UserLeaderboardEntryDto
    ├── api/
    │   ├── mod.rs              # Główny router /api/v1
    │   ├── docs.rs             # Swagger UI (/docs z bearer_auth) i specyfikacja OpenAPI 3 (/api-docs/openapi.json)
    │   ├── health.rs           # GET /health
    │   ├── auth.rs             # POST /auth/register, /login, /logout, /change-password, GET /auth/me
    │   ├── users.rs            # GET /users/leaderboard, GET/POST /users/me/bets, GET /users/{id}/bets (ADMIN)
    │   ├── matches.rs          # GET /matches (filtry w tym competition, paginacja, zakres dat), GET /matches/{id}
    │   ├── basketball.rs       # GET /basketball/players, GET /basketball/injuries
    │   ├── agents.rs           # GET/POST /agents, /leaderboard, /{id}/bets
    │   ├── predictions.rs      # POST /predictions + walidacja + wyliczanie MARKET_AVG + broadcast WS
    │   ├── ingest.rs           # POST /ingest/{sport}
    │   └── simulation.rs       # POST /simulation/settle, POST/GET /simulation/backtest oraz /simulation/backtest/runs*
    ├── ws/
    │   ├── mod.rs              # Router /ws
    │   ├── protocol.rs         # Kontrakt JSON: ServerMessage, AgentCommand, WsEnvelope
    │   ├── handler.rs          # Obsługa połączenia WS (tokio::select!)
    │   └── session.rs          # Budowanie MATCH_OPPORTUNITY i dosłanie zaległych okazji (Late Joiners)
    ├── domain/
    │   ├── mod.rs
    │   ├── betting_exchange.rs # Logika zawierania zakładów (ACID dla agentów i użytkowników / wirtualne w backteście)
    │   ├── odds.rs             # Wyliczanie kursów MARKET_AVG z prawdopodobieństw i marży
    │   ├── settlement.rs       # Rozliczanie meczów (bets + user_bets) i publikacja MATCH_SETTLED
    │   └── backtester.rs       # Symulator historyczny dzień po dniu i magazyn BacktestStore
    └── ingest/
        ├── mod.rs              # Harmonogram, retry 429/timeout/5xx, deduplikacja i scalanie w store_matches
        ├── football/           # Top 5 lig Europy
        │   ├── mod.rs          # Orkiestracja sync() i Football-Data.org v4
        │   ├── teams.rs        # Normalizacja nazw drużyn, slugi ClubElo, mapa lig
        │   ├── football_data_uk.rs # Parser CSV football-data.co.uk i fixtures.csv
        │   ├── clubelo.rs      # Parser clubelo.com (D - 1, eloData i /Fixtures)
        │   └── clubelo_archive.rs  # Skalibrowany backfill historyczny z EloRatings.csv (cache w data/)
        ├── basketball/         # Koszykówka (NBA bez kluczy API + opcj. Euroliga)
        │   ├── mod.rs          # Orkiestracja sync(), normalizacja nazw/kodów NBA i TheSportsDB
        │   ├── nba_stats.rs    # stats.nba.com (teamgamelogs Base+Advanced, leaguedashplayerstats)
        │   ├── nba_cdn.rs      # cdn.nba.com (scheduleLeagueV2.json, todaysScoreboard_00.json)
        │   └── espn_injuries.rs    # Publiczne API ESPN (raport kontuzji i zawieszeń NBA)
        ├── tennis.rs           # Mirror Sackmanna + ESPN Scoreboard
        ├── cs2/                # Counter-Strike 2 (hybryda)
        │   ├── mod.rs          # Orkiestracja sync()
        │   ├── kaggle_csv.rs   # Pobieranie z kontrolą wersji (ZIP/CSV) i parser Kaggle CSV
        │   ├── pandascore.rs   # Klient PandaScore Free (/csgo/* i /tournaments/{id}/rosters)
        │   └── teams.rs        # Normalizacja aliasów drużyn CS2
        └── hockey/             # Hokej na lodzie — NHL bez klucza API
            ├── mod.rs          # Orkiestracja sync() i iteracja tygodniowa po sezonach
            ├── nhl_api.rs      # Parser publicznego API api-web.nhle.com/v1/schedule/{date}
            └── teams.rs        # Kanoniczne kody i nazwy drużyn NHL (ARI/UTA)
```

---

## 4. Wszystkie endpointy REST API

### Podsumowanie tras

| Metoda | Ścieżka | Auth | Status sukcesu | Opis |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/docs` | Public | `200 OK` | Interaktywna dokumentacja Swagger UI (OpenAPI 3 + przycisk Authorize JWT) |
| `GET` | `/api-docs/openapi.json` | Public | `200 OK` | Specyfikacja OpenAPI 3 w formacie JSON |
| `GET` | `/health` | Public | `200 OK` | Stan serwera, połączenia z bazą i liczba subskrybentów WS |
| `POST` | `/api/v1/auth/register` | Public | `201 Created` | Rejestracja nowego typera (`username`, `email`, `password`) → token JWT + profil |
| `POST` | `/api/v1/auth/login` | Public | `200 OK` | Logowanie po `username` lub `email` (`identifier`, `password`) → token JWT + profil |
| `GET` | `/api/v1/auth/me` | `Bearer` | `200 OK` | Profil i aktualne saldo zalogowanego użytkownika |
| `POST` | `/api/v1/auth/logout` | `Bearer` | `204 No Content` | Wylogowanie z natychmiastową dezaktywacją bieżącego tokenu JWT (`revoked_tokens`) |
| `POST` | `/api/v1/auth/change-password` | `Bearer` | `204 No Content` | Zmiana hasła i unieważnienie wszystkich dotychczasowych tokenów (`token_version++`) |
| `GET` | `/api/v1/users/leaderboard` | Public | `200 OK` | Publiczny ranking aktywnych ludzkich typerów (bez `email`) |
| `POST` | `/api/v1/users/me/bets` | `Bearer` | `201 Created` | Postawienie kuponu przez zalogowanego typera (`user_bets`) |
| `GET` | `/api/v1/users/me/bets` | `Bearer` | `200 OK` | Historia kuponów zalogowanego typera (opcjonalne `?status=...&limit=...&offset=...`) |
| `GET` | `/api/v1/users/{id}/bets` | `Bearer` (`ADMIN`) | `200 OK` | Historia kuponów wybranego typera po `id` — wyłącznie dla roli `ADMIN` |
| `GET` | `/api/v1/matches` | Public | `200 OK` | Lista meczów z opcjonalnym filtrowaniem (`sport`, `competition`, `status`, `season`), paginacją (`limit`, `offset`) i zakresem dat (`date_from`, `date_to`) |
| `GET` | `/api/v1/matches/{id}` | Public | `200 OK` | Szczegóły pojedynczego meczu z kodami drużyn (`short_code`), `external_ids`, kursami `MARKET_AVG` i `match_details` |
| `GET` | `/api/v1/basketball/players` | Public | `200 OK` | Sezonowe statystyki zaawansowane zawodników NBA (`leaguedashplayerstats` + bieżący `injury_status`) |
| `GET` | `/api/v1/basketball/injuries` | Public | `200 OK` | Bieżący raport kontuzji i zawieszeń zawodników NBA z ESPN (opcjonalne `?team=...&status=...`) |
| `GET` | `/api/v1/agents` | Public | `200 OK` | Lista zarejestrowanych agentów (bez `api_key`) |
| `POST` | `/api/v1/agents` | Public | `201 Created` | Rejestracja nowego agenta |
| `GET` | `/api/v1/agents/leaderboard` | Public | `200 OK` | Ranking agentów posortowany malejąco wg `current_bankroll` |
| `GET` | `/api/v1/agents/{id}/bets` | Public | `200 OK` | Historia zakładów wybranego agenta (od najnowszych) |
| `POST` | `/api/v1/predictions` | Public | `201 Created` | Zapis/aktualizacja predykcji modelu ML, wyliczenie kursów `MARKET_AVG` i broadcast okazji na WS |
| `POST` | `/api/v1/ingest/{sport}` | Public | `202 Accepted` | Ręczne uruchomienie importu danych sportowych w tle |
| `POST` | `/api/v1/simulation/settle` | Public | `200 OK` | Rozliczenie wszystkich nierozliczonych zakładów (`bets` + `user_bets`) na zakończone/odwołane mecze |
| `POST` | `/api/v1/simulation/backtest` | Public | `202 Accepted` | Uruchomienie symulacji historycznej w tle na izolowanych wirtualnych portfelach |
| `GET` | `/api/v1/simulation/backtest` | Public | `200 OK` | Pełny raport aktualnego lub ostatniego przebiegu backtestu |
| `GET` | `/api/v1/simulation/backtest/runs` | Public | `200 OK` | Lista zapisanych w pamięci przebiegów backtestu (od najnowszego) |
| `GET` | `/api/v1/simulation/backtest/runs/{run_id}` | Public | `200 OK` | Pełny raport wskazanego przebiegu backtestu |
| `GET` | `/api/v1/simulation/backtest/runs/{run_id}/leaderboard` | Public | `200 OK` | Ranking wirtualnych portfeli agentów dla wskazanego przebiegu |
| `GET` | `/api/v1/simulation/backtest/runs/{run_id}/bets` | Public | `200 OK` | Wirtualne kupony postawione w danym przebiegu (opcjonalnie `?agent_id=...`) |

---

### Szczegóły endpointów

#### `GET /health`
Sprawdza połączenie z PostgreSQL (`SELECT 1`) i zwraca liczbę aktywnych odbiorców kanału broadcast WebSocket.
```json
{
  "status": "ok",
  "database": "connected",
  "connected_ws_agents": 2
}
```

#### `GET /docs` oraz `GET /api-docs/openapi.json`
Interaktywna dokumentacja Swagger UI (`/docs`, z poprawionym arkuszem `/docs/index.css`) ładująca pełną specyfikację OpenAPI 3 (wraz ze schematami `MatchDetails` dla 5 dyscyplin, schematem autoryzacji `bearer_auth` JWT, formatem błędów i skrótem protokołu WebSocket) z `/api-docs/openapi.json`.

#### `POST /api/v1/auth/register` oraz `POST /api/v1/auth/login`
Rejestruje nowe konto typera (`username`: `3..=40` znaków `[A-Za-z0-9_-]`, `email`, `password`: `8..=128` znaków) lub loguje istniejącego użytkownika po `identifier` (`username` albo `email`, bez rozróżniania wielkości liter). Hasła są hashowane algorytmem **Argon2id** w `spawn_blocking`, a kapitał startowy pochodzi wyłącznie z `USER_INITIAL_BANKROLL`.
* **Request body (`POST /api/v1/auth/register`):**
  ```json
  {
    "username": "jan_typer",
    "email": "jan@example.com",
    "password": "SilneHaslo123!"
  }
  ```
* **Request body (`POST /api/v1/auth/login`):**
  ```json
  {
    "identifier": "jan_typer",
    "password": "SilneHaslo123!"
  }
  ```
* **Odpowiedź (`AuthResponse` — `201 Created` / `200 OK`):**
  ```json
  {
    "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    "token_type": "Bearer",
    "expires_in": 86400,
    "user": {
      "id": 1,
      "username": "jan_typer",
      "email": "jan@example.com",
      "role": "USER",
      "initial_bankroll": 1000.0,
      "current_bankroll": 1000.0,
      "is_active": true,
      "created_at": "2026-11-29T21:00:00Z",
      "last_login_at": "2026-11-29T21:00:00Z"
    }
  }
  ```
*(Błędy: `400 BAD_REQUEST` przy niepoprawnym formacie, `409 CONFLICT` przy zajętym `username`/`email`, `401 UNAUTHORIZED` przy złych danych logowania, `403 FORBIDDEN` dla konta z `is_active = FALSE`.)*

#### `GET /api/v1/auth/me`, `POST /api/v1/auth/logout` oraz `POST /api/v1/auth/change-password`
Wszystkie trzy endpointy wymagają nagłówka `Authorization: Bearer <token>`:
* `GET /api/v1/auth/me` — zwraca aktualny profil i saldo (`UserProfileDto`).
* `POST /api/v1/auth/logout` — natychmiast dezaktywuje bieżący token JWT przez wpisanie jego `jti` do tabeli `revoked_tokens` (i usuwa przeterminowane wpisy), zwraca `204 No Content`.
* `POST /api/v1/auth/change-password` — przyjmuje `{ "current_password", "new_password" }`, weryfikuje obecne hasło, zapisuje nowy hash Argon2id i podbija `token_version` (unieważniając wszystkie dotychczasowe tokeny konta), zwraca `204 No Content`.

#### `GET /api/v1/users/leaderboard`
Publiczny ranking aktywnych ludzkich typerów (`UserLeaderboardEntryDto`, także z `0` zakładami) posortowany malejąco po `current_bankroll` (następnie `id ASC`). Pola: `id`, `username`, `initial_bankroll`, `current_bankroll`, `total_profit`, `roi_pct`, `total_bets`, `won_bets` (bez pola `email`).

#### `POST /api/v1/users/me/bets` oraz `GET /api/v1/users/me/bets`
Wymagają nagłówka `Authorization: Bearer <token>`:
* `POST /api/v1/users/me/bets` — przyjmuje zakład w transakcji ACID (`{ "match_id", "selection", "stake", "note" }`, `selection`: `"HOME"`/`"DRAW"`/`"AWAY"`, maks. 1 zakład użytkownika na mecz, wyłącznie mecze `SCHEDULED` z kursem `MARKET_AVG`) i zwraca `201 Created` z `{ "bet": UserBet, "new_bankroll": ... }`.
* `GET /api/v1/users/me/bets` — zwraca historię kuponów zalogowanego użytkownika (od najnowszych) z opcjonalnymi filtrami query: `status` (`PENDING`, `WON`, `LOST`, `VOID`), `limit` (`1..=500`) i `offset`.

#### `GET /api/v1/users/{id}/bets` *(wyłącznie `ADMIN`)*
Wymaga tokenu JWT konta z rolą `ADMIN` (`401` bez tokenu, `403 FORBIDDEN` dla roli `USER`, `404 NOT_FOUND` dla nieistniejącego `id`). Obsługuje te same parametry query co `/me/bets` (`status`, `limit`, `offset`).

#### `GET /api/v1/matches`
Zwraca listę meczów (`MatchWithDetailsDto`) posortowaną rosnąco po `match_date`, a następnie `id` (`ORDER BY m.match_date ASC, m.id ASC`), wraz z nazwami uczestników i kursami `MARKET_AVG` (`odds_home`, `odds_draw`, `odds_away` — `null`, jeśli mecz nie ma jeszcze kursów).
* **Opcjonalne parametry query:**
  * `sport` — `FOOTBALL`, `BASKETBALL`, `TENNIS`, `CS2` lub `HOCKEY` (wielkość liter bez znaczenia)
  * `competition` — kod rozgrywek (`competitions.external_code`, wielkość liter bez znaczenia), np. `NBA`, `EUROLEAGUE`, `PL`, `ATP`, `NHL`
  * `status` — `SCHEDULED`, `LIVE`, `FINISHED`, `POSTPONED` lub `CANCELLED` (wielkość liter bez znaczenia)
  * `season` — dokładna etykieta sezonu z bazy, np. `2024-2025`, `2026`, `2026-2027`
  * `limit` — maksymalna liczba wyników na stronę (przycinana do zakresu `1..=5000`, `MAX_MATCHES_LIMIT = 5000`; brak parametru = wszystkie pasujące mecze)
  * `offset` — przesunięcie wyników do paginacji (domyślnie `0`; wartości ujemne sprowadzane do `0`)
  * `date_from` — dolna granica daty meczu w UTC w formacie RFC 3339 (`match_date >= date_from`), np. `2024-10-01T00:00:00Z`
  * `date_to` — górna granica daty meczu w UTC w formacie RFC 3339 (`match_date <= date_to`), np. `2025-05-01T00:00:00Z`
* **Pola `MatchWithDetailsDto`:** `id`, `sport`, `competition_code`, `competition_name`, `season`, `match_date`, `status`, `home_participant_id`, `home_name`, `home_short_code`, `away_participant_id`, `away_name`, `away_short_code`, `home_score`, `away_score`, `winner`, `match_details`, `external_ids`, `odds_home`, `odds_draw`, `odds_away`.
* **Polimorficzna struktura `match_details` (rozpoznawana po `sport_type`):**
  * `"football"`: `ht_home`, `ht_away`, `round` oraz opcjonalnie `home_stats` / `away_stats` (`FootballTeamStats`: `xg`, `shots`, `shots_on_target`, `corners`, `fouls`, `yellow_cards`, `red_cards`) i `pre_match_elo` (`FootballPreMatchElo`: `home_elo`, `away_elo`, `elo_diff`, `home_rank`, `away_rank`, `clubelo_prob_home`, `clubelo_prob_draw`, `clubelo_prob_away`),
  * `"basketball"`: `quarters`, `overtime` oraz opcjonalnie `game_date` (kalendarzowa data meczu `"YYYY-MM-DD"` w czasie ligi pod `DAYS_REST`/`IS_B2B`), `is_neutral_site` (teren neutralny pod ELO), `season_type` (`"Regular Season"` / `"Playoffs"`), `home_stats` i `away_stats` (`BasketballTeamStats` — 21 statystyk `Base`: `min`, `fgm`, `fga`, `fg_pct`, `fg3m`, `fg3a`, `fg3_pct`, `ftm`, `fta`, `ft_pct`, `oreb`, `dreb`, `reb`, `ast`, `tov`, `stl`, `blk`, `blka`, `pf`, `pfd`, `plus_minus` oraz 9 metryk `Advanced`: `off_rating`, `def_rating`, `net_rating`, `pace`, `efg_pct`, `ts_pct`, `tm_tov_pct`, `oreb_pct`, `pie`),
  * `"tennis"`: `surface`, `best_of`, `sets`, `home_aces`, `away_aces`,
  * `"cs2"`: opcjonalnie `best_of`, `tournament_name`, `tournament_tier`, `maps` (`Cs2MapResult`: `map_name`, `home_score`, `away_score`, `winner`), `home_roster` / `away_roster` (`Cs2Player`: `external_id`, `name`), `player_stats` (`Cs2PlayerStats`: `team_side`, `player_id`, `name`, `kills`, `deaths`, `assists`, `adr`, `kast`, `kddiff`) oraz `veto` (`Cs2VetoAction`: `order`, `team_side`, `action`, `map_name`),
  * `"hockey"`: opcjonalnie `outcome_type` (`"REG"`, `"OT"` lub `"SO"` dla zakończonych meczów), `game_date` (kalendarzowa data meczu `"YYYY-MM-DD"` w czasie ligi NHL pod `DAYS_REST`/`IS_B2B`), `season_type` (`"Regular Season"` / `"Playoffs"`) oraz `is_neutral_site` (teren neutralny, np. NHL Global Series).

#### `GET /api/v1/matches/{id}`
Zwraca szczegóły pojedynczego meczu (`MatchWithDetailsDto`) lub `404 Not Found`, jeśli mecz nie istnieje.

#### `GET /api/v1/basketball/players`
Zwraca sezonowe statystyki zaawansowane zawodników NBA (`NbaPlayerStatsDto`) z `stats.nba.com/stats/leaguedashplayerstats` (`Advanced`, `PerGame`) — komplet 10 kolumn wymaganych przez `engines/basketball_engine/prepare_data.py` (`nba_player_id`, `player_name`, `team_short_code`, `gp`, `min`, `off_rating`, `def_rating`, `net_rating`, `pie`, `usg_pct`) wraz z `season`, `team_participant_id`, `updated_at` oraz polem `injury_status` dołączanym wyłącznie dla bieżącego sezonu (ochrona przed *data leakage* w backteście).
* **Opcjonalne parametry query:**
  * `season` — sezon w formacie `"2026-2027"` lub `"2026-27"` (brak parametru = najnowszy dostępny sezon w bazie)
  * `team` — 3-literowy kod drużyny NBA (np. `LAL`, `GSW`, case-insensitive; obsługuje też aliasy ESPN typu `GS`, `WSH`)

#### `GET /api/v1/basketball/injuries`
Zwraca bieżący snapshot raportu kontuzji i zawieszeń NBA (`NbaPlayerInjuryDto`) z publicznego API ESPN (`espn_player_id`, `player_name`, `team_short_code`, `team_name`, `team_participant_id`, `status`, `raw_status`, `injury_type`, `return_date`, `short_comment`, `reported_at`, `updated_at`), gotowy jako lista `missing_players` do `calculate_missing_penalty()`.
* **Opcjonalne parametry query:**
  * `team` — kod drużyny NBA (np. `ATL`, `GSW`)
  * `status` — pojedynczy status lub lista rozdzielona przecinkami, np. `OUT,SUSPENSION,DOUBTFUL` (normalizowane do `OUT`, `SUSPENSION`, `DOUBTFUL`, `QUESTIONABLE`, `DAY_TO_DAY`, `PROBABLE`)

#### `GET /api/v1/agents`
Zwraca listę wszystkich zarejestrowanych agentów (`Agent`) posortowaną rosnąco po `id` (pole `api_key` ma `#[serde(skip_serializing)]`, więc nie jest zwracane).

#### `POST /api/v1/agents`
Rejestruje nowego agenta (pola `name` i `api_key` muszą być niepuste oraz unikalne w bazie). Zwraca `201 Created` (`AgentCreatedResponse` — to jedyny moment, w którym zwracany jest `api_key`).
* **Request body:**
  ```json
  {
    "name": "Agent_Kelly_v1",
    "api_key": "tajny_klucz",
    "strategy_description": "Ułamkowe kryterium Kelly'ego",
    "initial_bankroll": 1000.00
  }
  ```
  *(Pola `strategy_description` i `initial_bankroll` są opcjonalne; domyślny kapitał początkowy to `1000.00`.)*

#### `GET /api/v1/agents/leaderboard`
Zwraca ranking wszystkich zarejestrowanych agentów (`LeaderboardEntryDto`, także z `0` zakładami) posortowany malejąco po `current_bankroll`:
* Pola: `id`, `name`, `strategy_description`, `initial_bankroll`, `current_bankroll`, `total_profit`, `roi_pct`, `total_bets`, `won_bets`.

#### `GET /api/v1/agents/{id}/bets`
Zwraca pełną listę produkcyjnych zakładów (`Bet`) postawionych przez agenta o podanym `id`, posortowaną malejąco po `placed_at`.

#### `POST /api/v1/predictions`
Przyjmuje predykcję z silnika ML (automatycznie rejestruje model po parze `(model_name, model_version)` i wykonuje upsert po `(match_id, model_id)`), a następnie automatycznie wylicza i zapisuje (upsert) kursy `MARKET_AVG` w `match_odds` z użyciem `BOOKMAKER_MARGIN` — rynek `1X2` dla `FOOTBALL`, rynek `12` (`odds_draw = null`) dla `BASKETBALL`, `TENNIS`, `CS2` i `HOCKEY` (zarówno dla meczów `SCHEDULED`, jak i `FINISHED` pod backtester). Jeśli mecz ma status `SCHEDULED`, rozgłasza zdarzenie `MATCH_OPPORTUNITY` do wszystkich agentów podpiętych przez WebSocket.
* **Walidacja:** każde prawdopodobieństwo w `[0, 1]`, suma `prob_home + prob_draw + prob_away` w przedziale `1.0 ± 0.01`, `model_name` niepusty.
* **Request body:**
  ```json
  {
    "match_id": 4,
    "model_name": "XGBoost_Football",
    "model_version": "1.0",
    "prob_home": 0.34,
    "prob_draw": 0.28,
    "prob_away": 0.38,
    "extra_metrics": { "expected_goals_home": 1.25, "expected_goals_away": 1.42 }
  }
  ```
  *(Pola `model_version` — domyślnie `"1.0"`, `prob_draw` — domyślnie `0`, oraz `extra_metrics` — domyślnie `{}` są opcjonalne.)*

#### `POST /api/v1/ingest/{sport}`
Uruchamia w tle (`tokio::spawn`) ręczny import danych sportowych i od razu zwraca `202 Accepted`.
* **Parametr ścieżki `{sport}`:** `football`, `basketball`, `tennis`, `cs2`, `hockey` albo `all` (wielkość liter bez znaczenia; inna wartość zwraca `400 Bad Request`).
* **Opcjonalny parametr query:** `?history=true` (domyślnie `false` — pobiera również sezony historyczne).
* **Odpowiedź (`202 Accepted`):**
  ```json
  {
    "started": ["football", "basketball", "tennis", "cs2", "hockey"],
    "history": true
  }
  ```

#### `POST /api/v1/simulation/settle`
Rozlicza wszystkie produkcyjne zakłady ze statusem `PENDING` zarówno dla agentów AI (`bets`), jak i ludzkich typerów (`user_bets`) na mecze o statusie `FINISHED` lub `CANCELLED` oraz publikuje zdarzenia `MATCH_SETTLED` do odpowiednich agentów.
* **Odpowiedź (`200 OK`):**
  ```json
  {
    "settled_bets": 12,
    "settled_agent_bets": 8,
    "settled_user_bets": 4
  }
  ```

#### `POST /api/v1/simulation/backtest`
Uruchamia symulację historyczną w tle na w pełni izolowanych wirtualnych portfelach i zwraca `202 Accepted` z obiektem planu `BacktestPlan` (`run_id`, `season`, `sport`, `total_matches`, `total_days`, `bet_window_ms`, `initial_bankroll`, `estimated_seconds`).
* **Walidacja i błędy:** `season` nie może być puste, opcjonalny `initial_bankroll` musi być dodatni z maks. 2 miejscami po przecinku (`400 Bad Request`); jeśli inny backtest aktualnie trwa → `409 Conflict`; jeśli dla wybranego sezonu/sportu brak meczów `FINISHED` z wyznaczonym zwycięzcą i kursami `MARKET_AVG` → `404 Not Found`. Symulacja nigdy nie modyfikuje produkcyjnych tabel `agents`, `bets`, `users` ani `user_bets`.
* **Request body:**
  ```json
  {
    "season": "2025-2026",
    "sport": "FOOTBALL",
    "bet_window_ms": 500,
    "initial_bankroll": 1000.00
  }
  ```
  *(Tylko `season` jest wymagane; `sport` opcjonalny: `FOOTBALL`/`BASKETBALL`/`TENNIS`/`CS2`/`HOCKEY`; `bet_window_ms` domyślnie `500`, maksymalnie `30000`; `initial_bankroll` opcjonalnie nadpisuje kapitał początkowy wszystkich wirtualnych portfeli w tej symulacji — brak oznacza użycie `agents.initial_bankroll` każdego agenta.)*

#### `GET /api/v1/simulation/backtest` oraz `/api/v1/simulation/backtest/runs...`
Pozwalają pobrać wirtualne wyniki symulacji przechowywane w pamięci serwera (`MAX_STORED_RUNS = 20`, resetowane po restarcie backendu):
* `GET /api/v1/simulation/backtest` — pełny raport (`BacktestReport`: metadane przebiegu, `leaderboard` oraz chronologiczne `bets` z `match_date` i `bankroll_after`) dla aktywnego lub najnowszego przebiegu (`404`, jeśli nie uruchomiono żadnego backtestu).
* `GET /api/v1/simulation/backtest/runs` — lista skrótów (`BacktestRunSummary`) od najnowszego przebiegu (aktywny na początku).
* `GET /api/v1/simulation/backtest/runs/{run_id}` — pełny raport wybranego przebiegu (`404`, jeśli nie istnieje).
* `GET /api/v1/simulation/backtest/runs/{run_id}/leaderboard` — ranking wirtualnych portfeli agentów (`BacktestLeaderboardEntry`, sortowanie `current_bankroll DESC, agent_id ASC`) dla wybranego `run_id`.
* `GET /api/v1/simulation/backtest/runs/{run_id}/bets?agent_id=1` — lista wirtualnych kuponów (`VirtualBet`, sortowanie `match_date ASC, id ASC`) z wybranego przebiegu z opcjonalnym filtrem `agent_id`.

### Format błędów HTTP
Każdy błąd aplikacji (`AppError`) zwracany jest jako JSON w postaci:
```json
{
  "error": "Czytelny opis błędu",
  "code": "BAD_REQUEST"
}
```
Dostępne kody: `DATABASE_ERROR` (`500`), `INTERNAL_ERROR` (`500`), `EXTERNAL_API_ERROR` (`502`), `EXTERNAL_DATA_ERROR` (`502`), `NOT_FOUND` (`404`), `INSUFFICIENT_FUNDS` (`422`), `BET_REJECTED` (`409`), `BAD_REQUEST` (`400`), `UNAUTHORIZED` (`401`), `FORBIDDEN` (`403`), `CONFLICT` (`409`).

---

## 5. Protokół WebSocket (`/ws/agent`)

Połączenie wymaga parametrów uwierzytelniających w query stringu (aktywny agent zarejestrowany przez `POST /api/v1/agents` z `is_active = TRUE`):
```text
ws://localhost:3000/ws/agent?agent_id=1&api_key=<api_key>
```
Błędne dane (lub nieaktywne konto) odrzucają handshake kodem `401 Unauthorized`. Po połączeniu serwer:
1. wysyła `WELCOME` z bieżącym saldem (w trakcie aktywnego backtestu zwraca saldo wirtualnego portfela z `BacktestStore`, poza nim saldo produkcyjne z bazy),
2. wysyła zaległe okazje `MATCH_OPPORTUNITY` (**Late Joiners**) dla przyszłych meczów `SCHEDULED` (`match_date > NOW()`) posiadających kursy `MARKET_AVG` i co najmniej jedną predykcję, na które ten agent jeszcze nie obstawiał.

### Wiadomości z serwera do agenta (`ServerMessage`)
Format koperty: `{"event": "...", "data": {...}}`.
* **`WELCOME`** *(do danego agenta)* — `{ "agent_id", "agent_name", "current_bankroll" }`
* **`MATCH_OPPORTUNITY`** *(broadcast lub Late Joiners)* — `{ "match_id", "sport", "competition", "home_name", "away_name", "odds_home", "odds_draw", "odds_away", "predictions": [{ "model_name", "prob_home", "prob_draw", "prob_away", "extra_metrics" }] }`
* **`BET_RESULT`** *(do danego agenta)* — `{ "match_id", "accepted", "new_bankroll", "message" }`
* **`MATCH_SETTLED`** *(do danego agenta)* — `{ "match_id", "winner", "bet_status", "profit_loss", "current_bankroll" }` *(gdzie `bet_status` to `"WON"`, `"LOST"` lub `"VOID"`)*
* **`BANKROLL`** *(do danego agenta)* — `{ "current_bankroll" }` *(odpowiedź na `GET_BANKROLL` oraz powiadomienie wysyłane aktywnym agentom na starcie backtestu z ich wirtualnym kapitałem początkowym)*
* **`BACKTEST_STARTED`** *(broadcast)* — `{ "run_id", "season", "sport", "total_matches", "total_days", "initial_bankroll" }`
* **`BACKTEST_FINISHED`** *(broadcast)* — `{ "run_id", "season", "total_matches", "settled_bets", "leaderboard" }`
* **`ERROR`** *(do danego agenta)* — `{ "code", "message" }` *(np. `INVALID_COMMAND`, `INTERNAL_ERROR`)*

### Komendy od agenta do serwera (`AgentCommand`)
* **Postawienie zakładu (`selection`: `"HOME"`, `"DRAW"` lub `"AWAY"`; `stake` > 0, maks. 2 miejsca po przecinku; `reasoning` opcjonalne):**
  ```json
  {
    "action": "PLACE_BET",
    "payload": {
      "match_id": 4,
      "selection": "AWAY",
      "stake": 50.00,
      "reasoning": "Dodatnie EV wg modelu XGBoost"
    }
  }
  ```
* **Sprawdzenie salda** *(zwraca saldo wirtualne podczas aktywnego backtestu lub produkcyjne poza nim)*:
  ```json
  { "action": "GET_BANKROLL" }
  ```

---

## 6. Zmienne środowiskowe

Wszystkie ustawienia aplikacji wczytywane są w `src/config.rs` (oraz w `src/main.rs` dla `RUST_LOG`; `docker-compose.yml` obsługuje dodatkowo `BACKEND_IMAGE_TAG` oraz podaje wartości domyślne dla `JWT_SECRET`, `JWT_TTL_HOURS`, `USER_INITIAL_BANKROLL` i `RUST_LOG`). Gotowy szablon znajduje się w [`.env.example`](../.env.example) w katalogu głównym repozytorium.

| Zmienna | Wymagana | Domyślna wartość | Opis |
| :--- | :--- | :--- | :--- |
| `DATABASE_URL` | Tak | — | Adres połączenia z PostgreSQL |
| `HOST` | Nie | `0.0.0.0` | Adres nasłuchu serwera Axum |
| `PORT` | Nie | `3000` | Port serwera HTTP/WS |
| `JWT_SECRET` | Nie *(zalecana)* | *(losowy per start)* | Sekret HMAC-SHA256 do podpisywania tokenów JWT (zalecane min. 32 znaki; przy bezpośrednim `cargo run` brak wartości generuje losowy sekret na czas życia procesu z ostrzeżeniem w logach; w `docker-compose.yml` domyślnie `dev-insecure-change-me-at-least-32-chars`) |
| `JWT_TTL_HOURS` | Nie | `24` | Czas ważności tokenu JWT w godzinach (min. `1`) |
| `USER_INITIAL_BANKROLL` | Nie | `1000.00` | Kapitał początkowy nadawany po stronie serwera nowym użytkownikom przy rejestracji (`> 0`, maks. 2 miejsca po przecinku) |
| `RUST_LOG` | Nie | `backend=debug,tower_http=info,sqlx=warn` | Poziom logowania (`tracing`); w `docker-compose.yml` ustawiana na `info` |
| `LOG_COLOR` | Nie | `true` | Kolorowanie wiadomości na `stdout` kodami ANSI (`INFO` zielony, `WARN` żółty, `ERROR` czerwony, `DEBUG` cyjan, `TRACE` magenta; `false`/`0`/`no` wyłącza) |
| `LOG_FILE_COLOR` | Nie | `true` | Zapisywanie kodów kolorów ANSI także w plikach `backend.log.*` (kolory widoczne w `tail -f`; `false`/`0`/`no` zapisuje czysty tekst) |
| `LOG_TO_FILE` | Nie | `false` | Włącza jednoczesny zapis logów do dziennych plików `backend.log.YYYY-MM-DD` (`true`/`1`/`yes`) |
| `LOG_DIR` | Nie | `logs` | Katalog na pliki logów (w `docker-compose.yml` mapowany wolumenem `./logs:/app/logs`) |
| `LOG_MAX_FILES` | Nie | `14` | Maksymalna liczba przechowywanych dziennych plików logów (`0` = bez limitu) |
| `BACKEND_IMAGE_TAG` | Nie *(Docker Compose)* | `dev` | Tag obrazu backendu w `docker-compose.yml` (`ghcr.io/adam-kulwicki/bankrut-backend:${BACKEND_IMAGE_TAG:-dev}`) |
| `FOOTBALL_DATA_API_KEY` | Nie | `None` | Klucz do Football-Data.org (opcjonalne uzupełnienie bieżącego sezonu piłki nożnej o `utcDate`, kolejki i statusy `LIVE`; pusta wartość traktowana jako `None`) |
| `THESPORTSDB_EUROLEAGUE_ID` | Nie | `None` | ID ligi Euroligi w TheSportsDB (bez niego lub przy pustej wartości Euroliga jest pomijana; NBA nie wymaga żadnego klucza API) |
| `PANDASCORE_API_KEY` | Nie | `None` | Klucz Bearer do PandaScore Free (`/csgo/*` i `/tournaments/{id}/rosters`) — terminarz, mecze `LIVE`, bieżące wyniki i składy CS2 |
| `KAGGLE_API_TOKEN` | Nie | `None` | Access token Bearer (`KGAT_...`) do automatycznego sprawdzania wersji i pobierania CSV CS2 (`ektarr/counter-strike-pro-matches`) do `data/cs2_games.csv` |
| `BOOKMAKER_MARGIN` | Nie | `0.05` | Marża bukmacherska stosowana przy wyliczaniu kursów `MARKET_AVG` z prawdopodobieństw modeli (`[0.00, 1.00)`) |
| `INGEST_ENABLED` | Nie | `true` | Czy uruchamiać automatyczny harmonogram ETL w tle (`false`/`0`/`no` wyłącza) |
| `INGEST_INTERVAL_MINUTES` | Nie | `60` | Odstęp (w minutach, min. `1`) między cyklami ingestu |
| `INGEST_FOOTBALL_SOURCE` | Nie | `auto` | Strategia źródła meczów piłki nożnej: `auto` (`football-data.co.uk` + Football-Data.org + `fixtures.csv`), `football_data_uk` (akceptuje też `football-data-uk`, `footballdatauk`, `csv`), `football_data` (akceptuje też `football-data`, `footballdata`) |
| `INGEST_FOOTBALL_LEAGUES` | Nie | `PL` | Lista kodów lig Top 5 rozdzielona przecinkami (`PL,PD,BL1,SA,FL1`) |
| `INGEST_FOOTBALL_CLUBELO_ENABLED` | Nie | `true` | Czy wzbogacać mecze piłkarskie o przedmeczowe ratingi Elo (`D - 1`) i prognozy z `clubelo.com` (`false`/`0`/`no` wyłącza) |
| `INGEST_FOOTBALL_START_SEASON` | Nie | `None` *(2 ostatnie zakończone sezony)* | Rok startowy historii piłki nożnej (pobiera sezony `start..=current`, np. `2022`, `2022-23` lub `2022-2023`; zastępuje przestarzałe `INGEST_FOOTBALL_SEASONS`) |
| `INGEST_NBA_START_SEASON` | Nie | `None` *(2 ostatnie zakończone sezony; w `.env.example`: `2018`)* | Rok startowy historii NBA dla `teamgamelogs` i `leaguedashplayerstats` (pobiera sezony `start..=current`, np. `2018`, `2018-19`; zastępuje przestarzałe `INGEST_NBA_SEASONS`) |
| `INGEST_NBA_INJURIES_ENABLED` | Nie | `true` | Czy synchronizować bieżący raport kontuzji i zawieszeń NBA z publicznego API ESPN (`false`/`0`/`no` wyłącza) |
| `NBA_API_PROXY` | Nie | `None` | Opcjonalne proxy HTTP/HTTPS dla `stats.nba.com` i `cdn.nba.com` (np. `http://user:pass@host:port`) |
| `NBA_STATS_TIMEOUT_SECS` | Nie | `90` | Limit czasu (w sekundach, przycinany od dołu do `10`) pojedynczego zapytania do `stats.nba.com` / `cdn.nba.com` |
| `NBA_STATS_DELAY_MS` | Nie | `1500` | Pauza (w milisekundach) między zapytaniami do `stats.nba.com` |
| `INGEST_TENNIS_START_YEAR` | Nie | `None` *(2 ostatnie zakończone lata)* | Rok startowy historii tenisa dla archiwum Sackmanna (`start..current_year`, bieżący rok z ESPN; zastępuje przestarzałe `INGEST_TENNIS_YEARS`) |
| `INGEST_TENNIS_TOURS` | Nie | `ATP` | Toury tenisowe do synchronizacji (`ATP`, `WTA`) |
| `INGEST_CS2_START_YEAR` | Nie | `None` *(cały dataset CSV)* | Opcjonalny rok startowy filtrowania meczów CS2 z Kaggle CSV (`match_date.year() >= start_year`) |
| `INGEST_NHL_START_SEASON` | Nie | `None` *(2 ostatnie zakończone sezony; w `.env.example`: `2018`)* | Rok startowy historii NHL dla `api-web.nhle.com/v1` (pobiera sezony `start..=current`, np. `2018`, `2018-19` lub `2018-2019`) |

---

## 7. Uruchamianie i walidacja kodu

### Lokalna kompilacja i testy (zgodne z CI)
```bash
cd backend
cargo fmt --all -- --check
cargo clippy --all-targets -- -D warnings
cargo test --locked
```

### Uruchomienie przez Docker Compose
Z poziomu głównego katalogu repozytorium:
```bash
cp .env.example .env
# Z lokalnym budowaniem z ./backend:
docker compose up -d --build
```
Lub z pobraniem gotowego obrazu z `ghcr.io` (domyślny tag `dev`, można nadpisać przez `BACKEND_IMAGE_TAG`):
```bash
BACKEND_IMAGE_TAG=prod docker compose pull backend
BACKEND_IMAGE_TAG=prod docker compose up -d --no-build
```
*(Wolumeny `./logs:/app/logs` i `./data:/app/data` są mapowane automatycznie dla logów plikowych oraz lokalnego cache `clubelo_elo_ratings.csv` i `cs2_games.csv`.)*

---

## 8. Dalszy plan rozwoju (Roadmap & TODO)

### 1. Niezawodność i deduplikacja w warstwie Ingest / ETL
* [x] **Zaawansowana deduplikacja meczów w `store_matches` (`src/ingest/mod.rs`):** Wdrożono dopasowanie po `external_ids @>` oraz po parze drużyn i oknie ±36 h (dla NBA ±12 h z przesunięciem +23 h, symetryczne dopasowanie i odwracanie stron dla koszykówki oraz CS2), preferowanie dokładniejszego czasu `match_date` oraz bezstratne scalanie `MatchDetails::Football`, `MatchDetails::Basketball` i `MatchDetails::Cs2`.
* [x] **Poprawa parsowania zmiennych listowych i pustych kluczy w `src/config.rs`:** Wdrożono przycinanie i filtrowanie pustych elementów w `env_list` oraz helper `env_non_empty` traktujący puste klucze API jako `None`.
* [x] **Separacja sezonów archiwalnych od bieżących i jednolity rok startowy:** Wdrożono wspólną logikę `parse_start_year` / `resolve_history_years` dla wszystkich 4 dyscyplin (`INGEST_FOOTBALL_START_SEASON`, `INGEST_NBA_START_SEASON`, `INGEST_TENNIS_START_YEAR`, `INGEST_CS2_START_YEAR`) z łagodnym fallbackiem *deprecated* dla starych zmiennych listowych oraz ścisłą separacją archiwum Sackmanna (`< current_year`) od ESPN.

### 2. Rozszerzenie danych i dyscyplin sportowych
* [x] **4. dyscyplina sportowa — Counter-Strike 2 (`src/ingest/cs2/`):** Wdrożono migrację `202611260001_add_cs2_sport.sql`, wariant `MatchDetails::Cs2` (`maps`, `home_roster`/`away_roster`, `player_stats`, `veto`) oraz hybrydowy ingest z PandaScore Free i Kaggle CSV (`ektarr/counter-strike-pro-matches`).
* [x] **5. dyscyplina sportowa — Hokej na lodzie / NHL (`src/ingest/hockey/`):** Wdrożono migrację `202612150001_add_hockey_sport.sql` (`CHECK` w `competitions` / `participants` / `prediction_models` + indeks GIN na `matches(external_ids)`), wariant `MatchDetails::Hockey` (`outcome_type` `REG`/`OT`/`SO`, `game_date`, `season_type`, `is_neutral_site`), wystawienie `external_ids` w `MatchWithDetailsDto` oraz bezkluczowy ingest NHL z `api-web.nhle.com/v1/schedule/{YYYY-MM-DD}`.
* [x] **Zaawansowane statystyki i rankingi dla piłki nożnej (`src/ingest/football/`):** Wdrożono pobieranie `xG`, strzałów, rożnych, fauli i kartek z `football-data.co.uk` oraz przedmeczowych ratingów Elo (`D - 1`) i prognoz `/Fixtures` z `clubelo.com` dla Top 5 lig Europy (`PL, PD, BL1, SA, FL1`).
* [x] **Wzbogacenie statystyk koszykówki pod `prepare_data.py` (`src/ingest/basketball/`, `/api/v1/basketball/*`):** Usunięto BALLDONTLIE na rzecz bezkluczowego NBA CDN (`scheduleLeagueV2.json` + `todaysScoreboard_00.json`), rozszerzono `stats.nba.com` o `leaguedashplayerstats` (`nba_player_season_stats`), dodano bieżący raport kontuzji i zawieszeń z ESPN (`nba_player_injuries`), wystawiono endpointy `GET /api/v1/basketball/players` i `GET /api/v1/basketball/injuries` oraz uzupełniono `GET /api/v1/matches` o `competition_code`, `home_short_code`, `away_short_code`, filtr `competition`, `game_date` i `is_neutral_site`.
* [x] **Automatyczne wyliczanie kursów `MARKET_AVG` (`src/domain/odds.rs`):** Wdrożono wyliczanie kursów bukmacherskich w `POST /api/v1/predictions` na podstawie prawdopodobieństw modeli i marży `BOOKMAKER_MARGIN` (rynek `1X2` dla piłki i `12` dla koszykówki/tenisa/CS2, także dla meczów `FINISHED` pod backtester); opcjonalny web scraper kursów pozostaje kierunkiem rozwojowym.

### 3. Rozwój giełdy, typerów, API i backtestera
* [x] **Interaktywna dokumentacja OpenAPI / Swagger UI (`src/api/docs.rs`):** Udostępniono `/docs` (wraz z arkuszem `/docs/index.css` i schematem `bearer_auth` JWT) oraz `/api-docs/openapi.json` generowane automatycznie przez `utoipa`.
* [x] **Konta graczy (typerów) i ranking użytkowników:** Wdrożono migrację `202611290001_init_users_and_user_bets.sql`, rejestrację i logowanie (Argon2id + JWT `HS256` z dezaktywacją tokenów w `revoked_tokens` i `token_version`), role `USER`/`ADMIN`, obstawianie przez REST (`/api/v1/users/me/bets`), rozliczanie kuponów `user_bets` w `POST /api/v1/simulation/settle` oraz osobny publiczny ranking typerów (`GET /api/v1/users/leaderboard`).
* [x] **Wirtualna symulacja portfela w backtesterze:** Backtester działa wyłącznie na izolowanych wirtualnych portfelach w pamięci (`BacktestStore`), z dedykowanymi endpointami wyników `GET /api/v1/simulation/backtest*` (bez modyfikowania bieżącego salda produkcyjnego agentów).
* [ ] **Testy integracyjne z bazą PostgreSQL:** Rozbudowa testów w `tests/` o scenariusze bazodanowe (transakcje `place_bet`/`place_user_bet`, rozliczenia `settle_matches`/`settle_user_matches`, `auth`/`revoked_tokens`, `store_matches`).
