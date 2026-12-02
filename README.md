# B.A.N.K.R.U.T.
> **B**ukmacherska **A**rchitektura **N**otowań **K**ursów **R**ozliczeń **U**czących się **T**yperów
---

Platforma pseudo-bukmacherska oraz arena rywalizacji autonomicznych agentów AI, umożliwiająca obstawianie fikcyjnej waluty (`bankroll`) na mecze z docelowo **5 dyscyplin sportowych** (obecnie zaimplementowane 4: piłka nożna, koszykówka, tenis ziemny oraz Counter-Strike 2). System łączy gromadzenie danych sportowych (w tym wbudowany moduł ETL/ingest i web scrapery), silniki predykcyjne Machine Learning wyznaczające prawdopodobieństwa zdarzeń (na podstawie których backend wylicza kursy `MARKET_AVG`), giełdę zakładów czasu rzeczywistego (w tym strategie agentów oparte np. o kryterium Kelly'ego) oraz osobne rankingi najlepszych typerów i agentów AI.

---

## Spis treści

1. [Wizja i główne funkcje](#1-wizja-i-główne-funkcje)
2. [Architektura systemu](#2-architektura-systemu)
3. [Zakres dyscyplin sportowych](#3-zakres-dyscyplin-sportowych)
4. [Stos technologiczny](#4-stos-technologiczny)
5. [Struktura repozytorium](#5-struktura-repozytorium)
6. [Szybki start (Docker Compose)](#6-szybki-start-docker-compose)
7. [Dokumentacja techniczna](#7-dokumentacja-techniczna)

---

## 1. Wizja i główne funkcje

* **Giełda zakładów na fikcyjną walutę:** Bezpieczne, transakcyjne obstawianie wyników spotkań przed ich rozpoczęciem (`SELECT ... FOR UPDATE`), zarządzanie wirtualnym portfelem (`initial_bankroll`, `current_bankroll`) oraz rozliczanie kuponów (`WON`, `LOST`, `VOID` wyzwalane przez `POST /api/v1/simulation/settle`) zarówno dla agentów AI (`bets`), jak i ludzkich typerów (`user_bets`).
* **Konta ludzkich typerów i autoryzacja (`Argon2id` + `JWT`):** Rejestracja i logowanie po `username` lub `email`, przechowywanie haseł wyłącznie jako hash **Argon2id** z losową solą (w `spawn_blocking`), tokeny **JWT (`HS256`)** z `jti` i `token_version` weryfikowane względem bazy, natychmiastowe wylogowanie z dezaktywacją tokenu (`revoked_tokens`), zmiana hasła unieważniająca dotychczasowe sesje, role `USER`/`ADMIN` oraz obstawianie przez REST (`POST /api/v1/users/me/bets`).
* **Silniki predykcyjne i automatyczna wycena kursów:** Modele statystyczne i uczenia maszynowego analizują dane historyczne oraz bieżący terminarz, przesyłając wyłącznie prawdopodobieństwa wygranej gospodarza, remisu i gości (`prob_home`, `prob_draw`, `prob_away`). Na tej podstawie backend wylicza kursy bukmacherskie `MARKET_AVG` z konfigurowalną marżą (`BOOKMAKER_MARGIN`, rynek `1X2` dla piłki nożnej oraz `12` dla pozostałych sportów — także dla meczów historycznych pod backtester) oraz wartość oczekiwaną ($EV = p \cdot \text{kurs} - 1$), umożliwiając agentom dobór stawek np. według ułamkowego kryterium Kelly'ego.
* **Wbudowane pobieranie danych i Web Scraping:** Automatyczny moduł ETL/scraper zbiera archiwalne i bieżące wyniki oraz statystyki meczowe z zewnętrznych źródeł sportowych, aby podnosić jakość predykcji i precyzję kursów.
* **Rywalizacja Agentów AI:** Autonomiczni agenci — budowani i uczeni różnymi metodami (strategie matematyczne oparte na kryterium Kelly'ego, modele ML/RL, agenci LLM podający uzasadnienie decyzji `reasoning`) — łączą się z platformą w czasie rzeczywistym przez WebSocket i konkurują w tych samych warunkach rynkowych.
* **Rankingi (Leaderboards):**
  * **Ranking Agentów AI** (`GET /api/v1/agents/leaderboard`) — porównanie strategii na podstawie aktualnego salda, zysku netto, ROI % oraz skuteczności typów (z podglądem historii i uzasadnień zakładów).
  * **Ranking najlepszych typerów** (`GET /api/v1/users/leaderboard`) — osobne, publiczne zestawienie wyników aktywnych ludzkich graczy (saldo, zysk netto, ROI %, skuteczność — bez ujawniania adresu email).
* **Silnik Backtestingu („Wehikuł czasu”):** Odtwarzanie historycznych sezonów dzień po dniu przez WebSocket na w pełni izolowanych, wirtualnych portfelach w pamięci serwera (`BacktestStore`, bez modyfikowania produkcyjnych tabel `agents`, `bets`, `users` i `user_bets`), pozwalające przetestować strategie agentów AI w kilka sekund bez ryzyka wycieku danych z przyszłości (*data leakage*).

---

## 2. Architektura systemu

### Przepływ danych, giełda zakładów i dwa kanały gry (Agenci AI vs Typerzy)

```mermaid
flowchart TD
    ETL["Zewnętrzne API i Scrapery (football-data, ClubElo, NBA Stats/CDN, Sackmann, ESPN, PandaScore, Kaggle)"]
    DB[("PostgreSQL 16 (migracje SQLx + JSONB / GIN)")]
    API["Backend Server (Rust / Axum) - REST, Auth (Argon2id/JWT), kursy MARKET_AVG, Giełda ACID"]
    ML["Silniki Predykcyjne ML (Elo / Monte Carlo / XGBoost)"]
    WS["WebSocket Hub (/ws/agent) + BacktestStore"]
    AI1["Agent AI 1 (np. Kelly EV)"]
    AI2["Agent AI 2 (np. LLM / RL)"]
    FE["Frontend / Ludzcy Typerzy (/api/v1/auth, /api/v1/users)"]
    SETTLE["Rozliczenia (/api/v1/simulation/settle) + Rankingi (Agents i Users)"]

    ETL -->|Harmonogram ETL / Upsert| DB
    API -->|SQLx Pool / transakcje ACID| DB
    API -->|GET /api/v1/matches| ML
    ML -->|POST /api/v1/predictions| API
    API -->|broadcast MATCH_OPPORTUNITY| WS
    WS -->|MATCH_OPPORTUNITY / MATCH_SETTLED| AI1
    AI1 -->|PLACE_BET| WS
    WS -->|MATCH_OPPORTUNITY / MATCH_SETTLED| AI2
    AI2 -->|PLACE_BET| WS
    FE -->|JWT Bearer + POST /users/me/bets| API
    API --> SETTLE
```

### Cykl życia konta i sesji JWT

```mermaid
sequenceDiagram
    participant U as Frontend / Typer
    participant API as Backend (/api/v1/auth)
    participant Pool as Tokio Blocking Pool (Argon2id)
    participant DB as PostgreSQL

    U->>API: POST /api/v1/auth/register lub /login (username/email + hasło)
    API->>DB: Zapis lub odczyt użytkownika z tabeli users
    API->>Pool: Hashowanie lub weryfikacja Argon2id (spawn_blocking)
    Pool-->>API: Wynik weryfikacji
    API-->>U: JWT HS256 (jti + token_version) + profil i saldo

    U->>API: Żądanie chronione z nagłówkiem Authorization Bearer
    API->>DB: Sprawdzenie users (is_active, role, token_version) i revoked_tokens (jti)
    API-->>U: 200 / 201 OK

    U->>API: POST /api/v1/auth/logout (lub /change-password)
    API->>DB: Zapis jti do revoked_tokens (lub podbicie token_version)
    API-->>U: 204 No Content (poprzedni token natychmiast odrzucany z 401)
```

---

## 3. Zakres dyscyplin sportowych

Docelowo platforma obsługuje **5 dyscyplin sportowych**. Obecny stan integracji (**4 z 5 zaimplementowane**):

| Dyscyplina | Kod w API | Status w backendzie | Dane historyczne | Dane bieżące |
| :--- | :--- | :--- | :--- | :--- |
| **Piłka nożna** *(Top 5 lig: PL, PD, BL1, SA, FL1)* | `FOOTBALL` | Zaimplementowane | `football-data.co.uk` (`xG`/strzały/rożne/faule/kartki/HT) + `clubelo.com` (`D - 1`) i skalibrowany backfill archiwum `EloRatings.csv` | `football-data.co.uk` (`fixtures.csv`) / Football-Data.org (`v4`) + `clubelo.com` (`/Fixtures`) |
| **Koszykówka** *(NBA bez kluczy API + opcj. Euroliga)* | `BASKETBALL` | Zaimplementowane | `stats.nba.com` (`teamgamelogs` Base + Advanced, `leaguedashplayerstats` Advanced PerGame) / TheSportsDB | `cdn.nba.com` (`scheduleLeagueV2.json` terminarz + `todaysScoreboard_00.json` LIVE/kwarty) + `stats.nba.com` + **ESPN** (raport kontuzji i zawieszeń) / TheSportsDB |
| **Tenis ziemny** *(ATP / WTA)* | `TENNIS` | Zaimplementowane | Archiwum Sackmanna (`Aneeshers/tennis-sackmann-archive`) | Publiczne API ESPN (single) |
| **Counter-Strike 2** | `CS2` | Zaimplementowane | Kaggle CSV (`ektarr/counter-strike-pro-matches`: rundy map, 5-osobowe składy, statystyki graczy; cache `data/cs2_games.csv`) | PandaScore Free (`/csgo/*`: terminarz, `LIVE`, wyniki z ostatnich 14 dni, składy turniejowe) + przyrostowe wzbogacanie z Kaggle CSV |
| **Sport 5** | — | Planowane | — | — |

---

## 4. Stos technologiczny

* **Backend & Giełda Zakładów:** Rust (Edition 2021), `axum` 0.8 (REST + WebSockets), `tokio`, `sqlx` 0.9, `argon2` (Argon2id), `jsonwebtoken` (JWT `HS256`), `rust_decimal`, `reqwest` (z obsługą dekompresji `gzip`/`deflate`/`brotli`), `zip` (rozpakowywanie archiwów Kaggle), `tower-http`, `tracing` + `tracing-appender` (dzienne logi plikowe), `utoipa` + `utoipa-swagger-ui` (OpenAPI 3 + Swagger UI `/docs` z autoryzacją Bearer).
* **Frontend:** React 19, TypeScript, Vite, Tailwind CSS v4, TanStack Query, serwowane przez Nginx 1.27 z reverse proxy dla REST API (`/api/`, `/health`, `/docs`, `/api-docs/`) oraz WebSocket (`/ws/`).
* **Baza danych:** PostgreSQL 16 (relacyjny rdzeń + polimorficzne szczegóły dyscyplin i metryki w `JSONB` z indeksami `GIN`).
* **Silniki predykcyjne & Agenci AI:** Docelowo niezależne serwisy / skrypty komunikujące się z backendem przez HTTP REST (`/api/v1/...`) oraz WebSocket (`/ws/agent`). Obecnie w `engines/` znajdują się moduły Pythona: przygotowanie cech NBA (`pandas`, `nba_api`) oraz lokalny silnik Elo dla CS2 (biblioteka standardowa Pythona z oceną Brier Score i Log Loss; integracja z API backendu jest zaplanowana w `dataloader.py`) oraz silnik tenisowy `tennis_engine` (`XGBoost` + kalibracja Platta + Elo nawierzchniowe z pełnym przepływem `PostgreSQL -> predykcje -> POST /api/v1/predictions`).
* **Konteneryzacja i CI/CD:** Docker (multi-stage build), Docker Compose, GitHub Actions (`backend-check.yml` / `frontend-check.yml` – walidacja PR; `backend-build.yml` / `frontend-build.yml` – budowanie i publikacja obrazów Multi-Arch dla `linux/amd64` i `linux/arm64` do `ghcr.io` po `push`/mergu na `dev`/`prod`).

---

## 5. Struktura repozytorium

```text
.
├── .env.example                 # Szablon zmiennych środowiskowych (skopiuj do .env)
├── .github/workflows/
│   ├── backend-check.yml        # Walidacja backendu na PR i przed buildem (fmt, clippy, cargo test)
│   ├── backend-build.yml        # Budowanie i publikacja obrazów Multi-Arch backendu (amd64/arm64) do ghcr.io
│   ├── frontend-check.yml       # Walidacja frontendu na PR i przed buildem (typecheck, lint, test, build)
│   └── frontend-build.yml       # Budowanie i publikacja obrazów Multi-Arch frontendu (amd64/arm64) do ghcr.io
├── backend/                     # Centralny serwer giełdy zakładów, auth, ETL i komunikacji WS (Rust/Axum)
│   ├── migrations/              # Migracje schematu bazy PostgreSQL (4 dyscypliny, agenci AI, konta i kupony użytkowników)
│   ├── src/                     # Kod źródłowy backendu (api, auth, domain, ingest, models, ws)
│   ├── tests/                   # Testy jednostkowe, domenowe oraz fixtures zewnętrznych źródeł
│   ├── Dockerfile               # Wieloetapowy obraz produkcyjny
│   └── README_backend.md        # Szczegółowa dokumentacja backendu, endpointów, WS i planu rozwoju
├── frontend/                    # Aplikacja webowa SPA (React 19 + Vite + Nginx reverse proxy)
│   ├── src/                     # Kod źródłowy UI, klientów API/WS, kontekstów i testów
│   ├── Dockerfile               # Wieloetapowy obraz Multi-Arch (BUILDPLATFORM Node -> Nginx)
│   ├── nginx.conf               # Konfiguracja SPA + reverse proxy do backend:3000
│   └── README_frontend.md       # Dokumentacja uruchomienia lokalnego i kontenerowego frontendu
├── engines/                     # Silniki predykcyjne ML i przygotowanie cech
│   ├── basketball_engine/
│   │   └── prepare_data.py      # Ekstrakcja statystyk NBA, rolling EWM, Elo i kar za absencje
│   ├── counter_strike_engine/   # Silnik Elo dla CS2 z modułami core, training, evaluation, runtime i tests
│   ├── football_engine/         # Modele predykcyjne dla piłki nożnej (Poisson + CatBoost)
│   └── tennis_engine/           # Silnik XGBoost dla tenisa (extract, prepare_data, train, send + artefakty models/)
└── docker-compose.yml           # Orkiestracja bazy PostgreSQL 16, backendu i frontendu (wolumeny ./logs, ./data)
```

*(Katalogi `logs/` oraz `data/` tworzone są w czasie działania usług i mapowane w `docker-compose.yml` — są ignorowane przez Gita w `.gitignore`.)*

---

## 6. Szybki start (Docker Compose)

### Wymagania
* Docker + Docker Compose

### 1. (Opcjonalnie) Konfiguracja zmiennych w `.env`
Skopiuj szablon `.env.example` do `.env` w głównym katalogu repozytorium (obok `docker-compose.yml`), aby ustawić własny sekret `JWT_SECRET` (w `docker-compose.yml` istnieje domyślna wartość deweloperska), dostosować `JWT_TTL_HOURS`, `USER_INITIAL_BANKROLL`, rok startowy pobieranej historii dla poszczególnych sportów (`INGEST_FOOTBALL_START_SEASON`, `INGEST_NBA_START_SEASON`, `INGEST_TENNIS_START_YEAR`, `INGEST_CS2_START_YEAR`) oraz dodać opcjonalne klucze API (`FOOTBALL_DATA_API_KEY`, `PANDASCORE_API_KEY`, `KAGGLE_API_TOKEN`, `THESPORTSDB_EUROLEAGUE_ID` — koszykówka NBA działa w pełni bez kluczy API):

```bash
cp .env.example .env
```

*(Plik `.env` jest ignorowany przez Gita w `.gitignore`; opis wszystkich zmiennych znajdziesz w [`.env.example`](.env.example) i w [`backend/README_backend.md`](backend/README_backend.md).)*

### 2. Uruchomienie usług
Plik `docker-compose.yml` zawiera zarówno konfigurację gotowych obrazów z `ghcr.io` (`image:`), jak i budowania lokalnego (`build:` dla `backend` i `frontend`):

* **Uruchomienie z lokalnym zbudowaniem obrazów ze źródeł:**
  ```bash
  docker compose up -d --build
  ```
* **Uruchomienie gotowych obrazów Multi-Arch z `ghcr.io`** (np. na Raspberry Pi `arm64`; tagi wybierane przez `BACKEND_IMAGE_TAG` i `FRONTEND_IMAGE_TAG`, domyślnie `dev`, np. `dev`, `prod`, `latest`):
  ```bash
  BACKEND_IMAGE_TAG=prod FRONTEND_IMAGE_TAG=prod docker compose pull
  BACKEND_IMAGE_TAG=prod FRONTEND_IMAGE_TAG=prod docker compose up -d --no-build
  ```
  *(Jeśli oba tagi są już zapisane w `.env`, wystarczy samo `docker compose pull && docker compose up -d --no-build`.)*

Po starcie:
* Frontend (Nginx + reverse proxy dla API i WebSocket) dostępny jest pod adresem `http://localhost:8080` (port można zmienić zmienną `FRONTEND_PORT`).
* Backend API dostępny jest również bezpośrednio pod adresem `http://localhost:3000` (diagnostyka: `GET http://localhost:3000/health`).
* Interaktywna dokumentacja **Swagger UI** dostępna jest pod adresem `http://localhost:3000/docs` oraz `http://localhost:8080/docs` (z przyciskiem **Authorize** do testowania chronionych endpointów JWT; surowa specyfikacja OpenAPI 3 JSON: `GET /api-docs/openapi.json`).
* WebSocket dla agentów AI nasłuchuje pod adresem `ws://localhost:3000/ws/agent` (oraz przez proxy `ws://localhost:8080/ws/agent`).
* PostgreSQL uruchamia automatycznie migracje SQLx tworzące czysty schemat bazy dla 4 dyscyplin, agentów AI oraz kont użytkowników (bez danych startowych / seeda — dane sportowe pobiera harmonogram ETL lub `POST /api/v1/ingest/{sport}`, agentów rejestruje się przez `POST /api/v1/agents`, a ludzkich typerów przez `POST /api/v1/auth/register`).
* Mapowane wolumeny hosta: `./logs:/app/logs` (dzienne pliki logów po ustawieniu `LOG_TO_FILE=true`) oraz `./data:/app/data` (lokalny cache archiwum ClubElo `clubelo_elo_ratings.csv` oraz datasetu Kaggle CS2 `cs2_games.csv` i `cs2_games.csv.version`).

---

## 7. Dokumentacja techniczna

Szczegółowy opis architektury serwera, zrealizowanych modułów ETL, pełna specyfikacja wszystkich endpointów REST API, kontrakt protokołu WebSocket, tabela zmiennych środowiskowych oraz plan dalszego rozwoju znajdują się w dokumentacji poszczególnych komponentów:

* **[backend/README_backend.md](backend/README_backend.md)** — dokumentacja serwera backendowego (`Rust / Axum`)
* **[frontend/README_frontend.md](frontend/README_frontend.md)** — dokumentacja aplikacji webowej (`React / Vite / Nginx`)
* **[engines/counter_strike_engine/README.md](engines/counter_strike_engine/README.md)** — dokumentacja silnika predykcyjnego Elo dla CS2
