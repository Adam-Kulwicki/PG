// src/models/basketball.rs
//! Modele DTO dla statystyk sezonowych zawodników NBA oraz raportu kontuzji i zawieszeń.

use chrono::{DateTime, NaiveDate, Utc};
use serde::{Deserialize, Serialize};
use sqlx::FromRow;
use utoipa::ToSchema;

/// Sezonowe statystyki zaawansowane zawodnika NBA zwracane przez `GET /api/v1/basketball/players`.
///
/// Zawiera wszystkie 10 kolumn wymaganych przez `engines/basketball_engine/prepare_data.py`
/// (`PLAYER_ID`, `PLAYER_NAME`, `TEAM_ABBREVIATION`, `GP`, `MIN`, `OFF_RATING`, `DEF_RATING`,
/// `NET_RATING`, `PIE`, `USG_PCT`) oraz opcjonalny bieżący status kontuzji (`injury_status`).
#[derive(Debug, Clone, Serialize, Deserialize, FromRow, ToSchema)]
pub struct NbaPlayerStatsDto {
    /// Etykieta sezonu w formacie `RRRR-RRRR`, np. `"2026-2027"`.
    #[schema(example = "2026-2027")]
    pub season: String,
    /// Oficjalny identyfikator zawodnika w `stats.nba.com` (`PLAYER_ID`).
    #[schema(example = 203999)]
    pub nba_player_id: i64,
    /// Pełne imię i nazwisko zawodnika (`PLAYER_NAME`).
    #[schema(example = "Nikola Jokic")]
    pub player_name: String,
    /// Oficjalny 3-literowy kod drużyny NBA (`TEAM_ABBREVIATION`), np. `"DEN"`, `"LAL"`.
    #[schema(example = "DEN")]
    pub team_short_code: String,
    /// Wewnętrzny identyfikator drużyny w tabeli `participants` (`null`, jeśli drużyna nie została jeszcze powiązana).
    #[schema(example = 12)]
    pub team_participant_id: Option<i32>,
    /// Liczba rozegranych meczów w sezonie (`GP`).
    #[schema(example = 20)]
    pub gp: i32,
    /// Średnia liczba minut na mecz (`MIN`, `PerGame`).
    #[schema(example = 35.8)]
    pub min: f64,
    /// Offensive Rating zawodnika (`OFF_RATING`).
    #[schema(example = 121.4)]
    pub off_rating: Option<f64>,
    /// Defensive Rating zawodnika (`DEF_RATING`).
    #[schema(example = 109.2)]
    pub def_rating: Option<f64>,
    /// Net Rating zawodnika (`NET_RATING`).
    #[schema(example = 12.2)]
    pub net_rating: Option<f64>,
    /// Player Impact Estimate (`PIE`).
    #[schema(example = 0.215)]
    pub pie: Option<f64>,
    /// Usage Percentage (`USG_PCT`).
    #[schema(example = 0.304)]
    pub usg_pct: Option<f64>,
    /// Aktualny znormalizowany status nieobecności z ESPN (`OUT`, `SUSPENSION`, `DAY_TO_DAY`, ...) — dołączany wyłącznie dla bieżącego sezonu.
    #[schema(example = "OUT")]
    pub injury_status: Option<String>,
    /// Czas ostatniej aktualizacji rekordu w bazie.
    pub updated_at: DateTime<Utc>,
}

/// Wpis bieżącego raportu kontuzji / zawieszeń NBA zwracany przez `GET /api/v1/basketball/injuries`.
#[derive(Debug, Clone, Serialize, Deserialize, FromRow, ToSchema)]
pub struct NbaPlayerInjuryDto {
    /// Identyfikator zawodnika w ESPN (jeśli dostępny w linkach profilu).
    #[schema(example = "3146557")]
    pub espn_player_id: Option<String>,
    /// Pełne imię i nazwisko zawodnika (do dopasowania z `player_name` / `missing_players`).
    #[schema(example = "Jock Landale")]
    pub player_name: String,
    /// Znormalizowany oficjalny 3-literowy kod drużyny NBA (np. `"ATL"`, `"GSW"`, `"NOP"`).
    #[schema(example = "ATL")]
    pub team_short_code: String,
    /// Znormalizowana pełna nazwa drużyny NBA.
    #[schema(example = "Atlanta Hawks")]
    pub team_name: String,
    /// Wewnętrzny identyfikator drużyny w tabeli `participants` (`null`, jeśli brak dopasowania).
    #[schema(example = 1)]
    pub team_participant_id: Option<i32>,
    /// Znormalizowany status nieobecności: `"OUT"`, `"SUSPENSION"`, `"DOUBTFUL"`, `"QUESTIONABLE"`, `"DAY_TO_DAY"` lub `"PROBABLE"`.
    #[schema(example = "OUT")]
    pub status: String,
    /// Oryginalny status z odpowiedzi ESPN (np. `"Out"`, `"Day-To-Day"`, `"Suspension"`).
    #[schema(example = "Out")]
    pub raw_status: String,
    /// Rodzaj / obszar urazu (np. `"Toe"`, `"Knee"`, `"Ankle"`).
    #[schema(example = "Toe")]
    pub injury_type: Option<String>,
    /// Przewidywana data powrotu do gry (`YYYY-MM-DD`), jeśli podana przez ESPN.
    pub return_date: Option<NaiveDate>,
    /// Krótki opis raportu medycznego z ESPN.
    #[schema(example = "Landale (toe) has been ruled out for Sunday's game against the Knicks.")]
    pub short_comment: Option<String>,
    /// Czas ostatniej aktualizacji wpisu po stronie ESPN.
    pub reported_at: Option<DateTime<Utc>>,
    /// Czas zapisania snapshotu w bazie.
    pub updated_at: DateTime<Utc>,
}
