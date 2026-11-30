# B.A.N.K.R.U.T. — Frontend (`React 19 + TypeScript + Vite + Tailwind CSS v4`)

Aplikacja webowa SPA dla platformy **B.A.N.K.R.U.T.** z podziałem ról:

* **Gość / zwykły użytkownik (`USER`):** **Zakłady Sportowe** (`/`), **Rankingi** (`/leaderboards`) oraz **Moje kupony** (`/my-bets` — wyłącznie po zalogowaniu).
* **Administrator (`ADMIN`):** dedykowany **Panel Admina** (`/admin`) z tworzeniem agentów AI i konsolą WebSocket (`/ws/agent`), symulacjami Backtestera, wstawianiem kursów (`POST /api/v1/predictions`), rozliczeniami (`settle`), importem ETL (`ingest`) oraz inspektorem użytkowników i diagnostyką (`/health`).

Zaprojektowana w ciemnej palecie barw:

* `#222831` — tło główne (`canvas`)
* `#393E46` — karty, panele i kupon (`surface`)
* `#948979` — obramowania, ikony i akcenty drugorzędne (`muted`)
* `#DFD0B8` — tekst główny, przyciski CTA i aktywne kursy (`accent`)

## Uruchomienie lokalne (tryb deweloperski)

Wymagany Node.js 20+ oraz działający backend pod adresem `http://localhost:3000` (`docker compose up -d db backend`).

```bash
cd frontend
npm ci
npm run dev
```

Aplikacja będzie dostępna pod adresem `http://localhost:5173`. Proxy Vite automatycznie przekierowuje zapytania `/api`, `/ws`, `/health`, `/docs` i `/api-docs` do `http://localhost:3000`.

## Uruchomienie pełnego stacku przez Docker Compose

Z głównego katalogu repozytorium:

```bash
docker compose up -d --build
```

Frontend (Nginx z reverse proxy dla REST i WebSocket) nasłuchuje domyślnie pod adresem `http://localhost:8080` (port można zmienić zmienną `FRONTEND_PORT`).

## Walidacja kodu (zgodna z `.github/workflows/frontend-check.yml`)

```bash
cd frontend
npm run typecheck
npm run lint
npm run test
npm run build
```
