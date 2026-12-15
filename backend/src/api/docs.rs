// src/api/docs.rs
//! Specyfikacja OpenAPI 3 i interaktywny Swagger UI (`/docs`).

use axum::{
    http::{header::CONTENT_TYPE, StatusCode},
    response::IntoResponse,
    routing::get,
    Router,
};
use utoipa::{
    openapi::security::{HttpAuthScheme, HttpBuilder, SecurityScheme},
    Modify, OpenApi,
};
use utoipa_swagger_ui::SwaggerUi;

/// Rejestruje schemat `bearer_auth` (JWT) w `components.securitySchemes` dla przycisku Authorize w Swagger UI.
struct SecurityAddon;

impl Modify for SecurityAddon {
    fn modify(&self, openapi: &mut utoipa::openapi::OpenApi) {
        if let Some(components) = openapi.components.as_mut() {
            components.add_security_scheme(
                "bearer_auth",
                SecurityScheme::Http(
                    HttpBuilder::new()
                        .scheme(HttpAuthScheme::Bearer)
                        .bearer_format("JWT")
                        .description(Some(
                            "Token JWT zwrócony przez `POST /api/v1/auth/register` lub `POST /api/v1/auth/login`",
                        ))
                        .build(),
                ),
            );
        }
    }
}

/// Nadpisanie `index.css` ładowanego przez Swagger UI po `swagger-ui.css`.
///
/// Domyślny arkusz Swagger UI 5 ustawia dla inline `<code>` duży pionowy `padding: 5px 7px`
/// bez zwiększenia `line-height` w `p`/`li`, przez co etykiety kodu nachodzą na sąsiednie
/// wiersze (szczególnie w trybie ciemnym).
pub const SWAGGER_CUSTOM_CSS: &str = r#"html {
    box-sizing: border-box;
    overflow: -moz-scrollbars-vertical;
    overflow-y: scroll;
}

*,
*:before,
*:after {
    box-sizing: inherit;
}

body {
    margin: 0;
    background: #fafafa;
}

.swagger-ui .markdown p,
.swagger-ui .renderedMarkdown p,
.swagger-ui .markdown li,
.swagger-ui .renderedMarkdown li {
    line-height: 1.75;
}

.swagger-ui .markdown li,
.swagger-ui .renderedMarkdown li {
    margin-bottom: 0.4em;
}

.swagger-ui .markdown code,
.swagger-ui .renderedMarkdown code {
    padding: 1px 6px;
    font-size: 0.9em;
    line-height: 1.4;
    vertical-align: baseline;
}

.swagger-ui .markdown pre > code,
.swagger-ui .renderedMarkdown pre > code {
    padding: 10px 12px;
    line-height: 1.5;
}

.swagger-ui .markdown table,
.swagger-ui .renderedMarkdown table {
    border-collapse: collapse;
    margin: 0.75em 0 1em;
    width: 100%;
}

.swagger-ui .markdown th,
.swagger-ui .renderedMarkdown th,
.swagger-ui .markdown td,
.swagger-ui .renderedMarkdown td {
    padding: 6px 10px;
    text-align: left;
    vertical-align: top;
    line-height: 1.55;
    border-bottom: 1px solid rgba(128, 128, 128, 0.25);
}
"#;

/// Główna definicja OpenAPI 3 dla REST API B.A.N.K.R.U.T.
#[derive(OpenApi)]
#[openapi(
    info(
        title = "B.A.N.K.R.U.T. Backend API",
        version = "0.1.0",
        description = concat!(
            "REST API platformy pseudo-bukmacherskiej i areny agentów AI **B.A.N.K.R.U.T.** ",
            "(giełda zakładów, moduł ETL/Ingest, silniki predykcyjne ML oraz izolowany silnik backtestingu).\n\n",
            "### Obsługiwane dyscypliny i rynki kursowe (`MARKET_AVG`)\n\n",
            "* **`FOOTBALL`** (rynek 1X2) — Top 5 lig (PL, PD, BL1, SA, FL1): football-data.co.uk, Football-Data.org v4, clubelo.com (D - 1) oraz skalibrowany backfill archiwalny EloRatings.csv.\n\n",
            "* **`BASKETBALL`** (rynek 12, bez remisu) — NBA bez kluczy API: stats.nba.com (teamgamelogs Base + Advanced, leaguedashplayerstats), cdn.nba.com (scheduleLeagueV2 + todaysScoreboard), ESPN (raport kontuzji); opcjonalnie Euroliga: TheSportsDB.\n\n",
            "* **`TENNIS`** (rynek 12, bez remisu) — ATP / WTA: archiwum Sackmanna oraz ESPN Scoreboard.\n\n",
            "* **`CS2`** (rynek 12, bez remisu) — PandaScore Free (/csgo/*) oraz Kaggle CSV (ektarr/counter-strike-pro-matches).\n\n",
            "* **`HOCKEY`** (rynek 12, bez remisu) — NHL bez klucza API: api-web.nhle.com/v1 (/schedule/{YYYY-MM-DD}, Regular Season + Playoffs, REG/OT/SO).\n\n",
            "Kursy `MARKET_AVG` wyliczane są automatycznie w `POST /api/v1/predictions` ze wzoru `O = 1 / (p * (1 + m))` ",
            "(domyślna marża BOOKMAKER_MARGIN = 0.05, zakres 1.01–100.00).\n\n",
            "### Standardowy format błędów HTTP\n\n",
            "Wszystkie błędy zwracają obiekt `ErrorResponse` w formacie JSON:\n\n",
            "```json\n",
            "{ \"error\": \"Czytelny opis błędu\", \"code\": \"BAD_REQUEST\" }\n",
            "```\n\n",
            "* `400` **`BAD_REQUEST`** — nieprawidłowe dane wejściowe lub parametry zapytania.\n\n",
            "* `401` **`UNAUTHORIZED`** — błędny `agent_id` / `api_key`, błędne dane logowania lub brak/nieważny/unieważniony token JWT.\n\n",
            "* `403` **`FORBIDDEN`** — konto nieaktywne lub brak wymaganej roli (np. `ADMIN`).\n\n",
            "* `404` **`NOT_FOUND`** — zasób (mecz, agent, użytkownik, przebieg backtestu) nie istnieje.\n\n",
            "* `409` **`CONFLICT`** / **`BET_REJECTED`** — konflikt stanu (np. zajęty login/email, backtest już trwa) lub zakład odrzucony regułami giełdy.\n\n",
            "* `422` **`INSUFFICIENT_FUNDS`** — stawka przekracza dostępne saldo portfela.\n\n",
            "* `500` **`DATABASE_ERROR`** / **`INTERNAL_ERROR`** — wewnętrzny błąd bazy danych PostgreSQL lub serwera.\n\n",
            "* `502` **`EXTERNAL_API_ERROR`** / **`EXTERNAL_DATA_ERROR`** — błąd komunikacji lub formatu danych zewnętrznego dostawcy.\n\n",
            "### Uwierzytelnianie ludzkich typerów (`/api/v1/auth`)\n\n",
            "* Hasła przechowywane są wyłącznie w postaci hasha **Argon2id** (PHC z losową solą).\n\n",
            "* Rejestracja (`POST /api/v1/auth/register`) i logowanie (`POST /api/v1/auth/login` przez `username` lub `email`) zwracają token **JWT HS256**, przekazywany jako `Authorization: Bearer <token>` (kliknij przycisk **Authorize** powyżej).\n\n",
            "* Wylogowanie (`POST /api/v1/auth/logout`) natychmiast dezaktywuje bieżący token w tabeli `revoked_tokens`, a zmiana hasła (`POST /api/v1/auth/change-password`) podbija `token_version` i unieważnia wszystkie dotychczasowe sesje.\n\n",
            "### Protokół WebSocket dla agentów AI (`/ws/agent`)\n\n",
            "* **Adres:** `ws://localhost:3000/ws/agent?agent_id={id}&api_key={key}` *(uwierzytelnienie aktywnego agenta przed upgrade'em — błąd zwraca 401 Unauthorized)*.\n\n",
            "* **Po połączeniu:** serwer wysyła `WELCOME` (podczas aktywnego backtestu z wirtualnym saldem z BacktestStore) oraz zaległe okazje `MATCH_OPPORTUNITY` (*Late Joiners*) dla przyszłych meczów SCHEDULED z kursami i predykcjami, na które agent jeszcze nie obstawił.\n\n",
            "#### Zdarzenia serwera (`{\"event\": \"...\", \"data\": {...}}`)\n\n",
            "* **`WELCOME`** — agent_id, agent_name, current_bankroll\n\n",
            "* **`MATCH_OPPORTUNITY`** — match_id, sport, competition, home_name, away_name, odds_home, odds_draw, odds_away, predictions\n\n",
            "* **`BET_RESULT`** — match_id, accepted, new_bankroll, message\n\n",
            "* **`MATCH_SETTLED`** — match_id, winner, bet_status, profit_loss, current_bankroll\n\n",
            "* **`BANKROLL`** — current_bankroll *(odpowiedź na GET_BANKROLL oraz saldo startowe na początku backtestu)*\n\n",
            "* **`BACKTEST_STARTED`** — run_id, season, sport, total_matches, total_days, initial_bankroll\n\n",
            "* **`BACKTEST_FINISHED`** — run_id, season, total_matches, settled_bets, leaderboard\n\n",
            "* **`ERROR`** — code (INVALID_COMMAND, INTERNAL_ERROR), message\n\n",
            "#### Komendy agenta\n\n",
            "```json\n",
            "{\n",
            "  \"action\": \"PLACE_BET\",\n",
            "  \"payload\": {\n",
            "    \"match_id\": 4,\n",
            "    \"selection\": \"AWAY\",\n",
            "    \"stake\": 50.00,\n",
            "    \"reasoning\": \"Dodatnie EV\"\n",
            "  }\n",
            "}\n",
            "```\n\n",
            "```json\n",
            "{ \"action\": \"GET_BANKROLL\" }\n",
            "```"
        )
    ),
    modifiers(&SecurityAddon),
    paths(
        crate::api::health::health_check,
        crate::api::auth::register,
        crate::api::auth::login,
        crate::api::auth::me,
        crate::api::auth::logout,
        crate::api::auth::change_password,
        crate::api::users::get_users_leaderboard,
        crate::api::users::place_my_bet,
        crate::api::users::get_my_bets,
        crate::api::users::get_user_bets_by_id,
        crate::api::matches::list_matches,
        crate::api::matches::get_match_by_id,
        crate::api::basketball::list_nba_players,
        crate::api::basketball::list_nba_injuries,
        crate::api::agents::list_agents,
        crate::api::agents::register_agent,
        crate::api::agents::get_leaderboard,
        crate::api::agents::get_agent_bets,
        crate::api::predictions::create_prediction,
        crate::api::ingest::trigger_ingest,
        crate::api::simulation::settle,
        crate::api::simulation::backtest,
        crate::api::simulation::get_latest_backtest,
        crate::api::simulation::list_backtest_runs,
        crate::api::simulation::get_backtest_run,
        crate::api::simulation::get_backtest_leaderboard,
        crate::api::simulation::get_backtest_bets,
    ),
    components(
        schemas(
            crate::error::ErrorResponse,
            crate::api::health::HealthResponse,
            crate::api::auth::RegisterRequestDto,
            crate::api::auth::LoginRequestDto,
            crate::api::auth::ChangePasswordRequestDto,
            crate::api::auth::AuthResponse,
            crate::models::user::UserProfileDto,
            crate::models::user::UserBet,
            crate::models::user::UserLeaderboardEntryDto,
            crate::api::users::PlaceUserBetDto,
            crate::api::users::PlacedUserBetResponse,
            crate::models::match_model::MatchWithDetailsDto,
            crate::models::match_model::MatchDetails,
            crate::models::match_model::FootballTeamStats,
            crate::models::match_model::FootballPreMatchElo,
            crate::models::match_model::BasketballTeamStats,
            crate::models::basketball::NbaPlayerStatsDto,
            crate::models::basketball::NbaPlayerInjuryDto,
            crate::models::match_model::Cs2MapResult,
            crate::models::match_model::Cs2Player,
            crate::models::match_model::Cs2PlayerStats,
            crate::models::match_model::Cs2VetoAction,
            crate::models::bet::Agent,
            crate::api::agents::CreateAgentDto,
            crate::api::agents::AgentCreatedResponse,
            crate::api::agents::LeaderboardEntryDto,
            crate::models::bet::Bet,
            crate::models::prediction::Prediction,
            crate::models::prediction::CreatePredictionDto,
            crate::api::ingest::IngestStartedResponse,
            crate::api::simulation::SettleResponse,
            crate::domain::backtester::BacktestParams,
            crate::domain::backtester::BacktestPlan,
            crate::domain::backtester::BacktestStatus,
            crate::domain::backtester::VirtualBet,
            crate::domain::backtester::BacktestLeaderboardEntry,
            crate::domain::backtester::BacktestRunSummary,
            crate::domain::backtester::BacktestReport,
        )
    ),
    tags(
        (name = "Health", description = "Diagnostyka serwera, połączenia z PostgreSQL oraz liczby aktywnych agentów WebSocket"),
        (name = "Auth", description = "Rejestracja, logowanie (Argon2id + JWT HS256), profil zalogowanego użytkownika, wylogowanie z dezaktywacją tokenu i zmiana hasła"),
        (name = "Users", description = "Publiczny ranking ludzkich typerów, stawianie kuponów przez REST oraz historia zakładów użytkowników"),
        (name = "Matches", description = "Przeglądanie, filtrowanie (w tym competition) i paginacja meczów sportowych (FOOTBALL, BASKETBALL, TENNIS, CS2, HOCKEY) wraz z kursami MARKET_AVG, external_ids i JSONB match_details"),
        (name = "Basketball", description = "Sezonowe statystyki zaawansowane zawodników NBA (leaguedashplayerstats) oraz bieżący raport kontuzji i zawieszeń (ESPN)"),
        (name = "Agents", description = "Rejestracja agentów AI, produkcyjny ranking ROI i historia kuponów"),
        (name = "Predictions", description = "Przyjmowanie prognoz z silników predykcyjnych ML, automatyczna wycena kursów MARKET_AVG i broadcast okazji na WebSocket"),
        (name = "Ingest", description = "Ręczne wyzwalanie synchronizacji danych sportowych (football, basketball, tennis, cs2, hockey, all) poza harmonogramem"),
        (name = "Simulation", description = "Rozliczanie kuponów produkcyjnych (agentów AI i użytkowników) oraz izolowany historyczny backtesting dzień po dniu (BacktestStore)")
    )
)]
pub struct ApiDoc;

/// Zwraca niestandardowy arkusz `/docs/index.css` poprawiający renderowanie Markdown w Swagger UI.
pub async fn swagger_custom_css() -> impl IntoResponse {
    (
        StatusCode::OK,
        [(CONTENT_TYPE, "text/css; charset=utf-8")],
        SWAGGER_CUSTOM_CSS,
    )
}

/// Zwraca router Swagger UI pod `/docs` powiązany ze specyfikacją `/api-docs/openapi.json`
/// oraz poprawionym arkuszem `/docs/index.css`.
pub fn swagger_ui() -> Router {
    Router::new()
        .route("/docs/index.css", get(swagger_custom_css))
        .merge(SwaggerUi::new("/docs").url("/api-docs/openapi.json", ApiDoc::openapi()))
}
