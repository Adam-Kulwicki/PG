# B.A.N.K.R.U.T. — Frontend (`React 19 + TypeScript + Vite + Tailwind CSS v4`)

Aplikacja webowa SPA dla platformy **B.A.N.K.R.U.T.** z podziałem ról:

* **Gość / zwykły użytkownik (`USER`):** **Zakłady Sportowe** (`/`), **Rankingi** (`/leaderboards`) oraz **Moje kupony** (`/my-bets` — wyłącznie po zalogowaniu).
* **Administrator (`ADMIN`):** dedykowany **Panel Admina** (`/admin`) z tworzeniem agentów AI i konsolą WebSocket (`/ws/agent`), symulacjami Backtestera, wstawianiem kursów (`POST /api/v1/predictions`), rozliczeniami (`settle`), importem ETL (`ingest`) oraz inspektorem użytkowników i diagnostyką (`/health`).

Zaprojektowana w 5-kolorowej palecie dopasowanej do maskotki **BANKRUT**:

* `#1F2041` — Space Indigo (tło główne `canvas`)
* `#4B3F72` — Vintage Grape (akcentowane powierzchnie, karty, odznaki i stany hover)
* `#F0A202` — Golden Orange (główne CTA, aktywne kursy, portfel, korona #1)
* `#F18805` — Tiger Orange (gradient CTA, akcenty interaktywne, podium #2)
* `#D95D39` — Fiery Terracotta (status `LIVE`, przegrane, akcenty ostrzegawcze, podium #3)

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

* **Z lokalnym zbudowaniem obrazów ze źródeł:**
  ```bash
  docker compose up -d --build
  ```
* **Z gotowych obrazów Multi-Arch (`linux/amd64` + `linux/arm64`) z GitHub Packages (`ghcr.io`), np. na Raspberry Pi:**
  ```bash
  BACKEND_IMAGE_TAG=prod FRONTEND_IMAGE_TAG=prod docker compose pull
  BACKEND_IMAGE_TAG=prod FRONTEND_IMAGE_TAG=prod docker compose up -d --no-build
  ```

Frontend (Nginx z reverse proxy dla REST i WebSocket) nasłuchuje domyślnie pod adresem `http://localhost:8080` (port można zmienić zmienną `FRONTEND_PORT`). Obrazy frontendu publikuje automatycznie workflow `.github/workflows/frontend-build.yml` pod adresem `ghcr.io/adam-kulwicki/bankrut-frontend` (`:dev`, `:prod`, `:latest`).

## Walidacja kodu (zgodna z `.github/workflows/frontend-check.yml`)

```bash
cd frontend
npm run typecheck
npm run lint
npm run test
npm run build
```
