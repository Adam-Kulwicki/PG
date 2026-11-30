// src/api/basketball.rs
//! Endpointy koszykarskie dla silnika predykcyjnego NBA (`prepare_data.py`):
//! statystyki sezonowe zawodników (`leaguedashplayerstats`) oraz raporty kontuzji i zawieszeń (ESPN).

use axum::{
    extract::{Query, State},
    routing::get,
    Json, Router,
};
use chrono::Utc;
use serde::Deserialize;
use utoipa::IntoParams;

use crate::{
    error::AppResult,
    ingest::{
        basketball::{normalize_espn_injury_status, normalize_nba_team_code},
        full_season_label, normalize_season_label, season_start_year,
    },
    models::basketball::{NbaPlayerInjuryDto, NbaPlayerStatsDto},
    state::AppState,
};

/// Trasy: `GET /players` oraz `GET /injuries`.
pub fn router() -> Router<AppState> {
    Router::new()
        .route("/players", get(list_nba_players))
        .route("/injuries", get(list_nba_injuries))
}

/// Parametry filtrowania dla `GET /api/v1/basketball/players`.
#[derive(Debug, Deserialize, IntoParams)]
#[into_params(parameter_in = Query)]
pub struct NbaPlayerFilter {
    /// Sezon NBA w formacie `"2026-2027"` lub `"2026-27"` (brak parametru = najnowszy dostępny sezon w bazie).
    #[param(example = "2026-2027")]
    pub season: Option<String>,
    /// Kod drużyny NBA (np. `"LAL"`, `"GSW"`, wielkość liter bez znaczenia; obsługuje też aliasy typu `"GS"`).
    #[param(example = "LAL")]
    pub team: Option<String>,
}

/// Parametry filtrowania dla `GET /api/v1/basketball/injuries`.
#[derive(Debug, Deserialize, IntoParams)]
#[into_params(parameter_in = Query)]
pub struct NbaInjuryFilter {
    /// Kod drużyny NBA (np. `"LAL"`, `"GSW"`, wielkość liter bez znaczenia).
    #[param(example = "ATL")]
    pub team: Option<String>,
    /// Filtr statusu nieobecności (pojedynczy lub lista rozdzielona przecinkami, np. `"OUT,SUSPENSION,DOUBTFUL"`).
    #[param(example = "OUT,SUSPENSION")]
    pub status: Option<String>,
}

/// Parsuje filtr statusów rozdzielony przecinkami i normalizuje każdą wartość do formatu z bazy.
pub fn parse_injury_status_filter(raw: Option<&str>) -> Vec<String> {
    raw.unwrap_or_default()
        .split(',')
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(normalize_espn_injury_status)
        .collect()
}

/// Sezonowe statystyki zaawansowane zawodników NBA (`leaguedashplayerstats` Advanced PerGame).
///
/// Dla bieżącego sezonu dołącza pole `injury_status` z bieżącego raportu kontuzji ESPN
/// (dla sezonów archiwalnych `injury_status` wynosi `null`, aby nie dopuścić do *data leakage*).
#[utoipa::path(
    get,
    path = "/api/v1/basketball/players",
    tag = "Basketball",
    params(NbaPlayerFilter),
    responses(
        (status = 200, description = "Lista statystyk zaawansowanych zawodników NBA", body = [NbaPlayerStatsDto]),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn list_nba_players(
    State(state): State<AppState>,
    Query(filter): Query<NbaPlayerFilter>,
) -> AppResult<Json<Vec<NbaPlayerStatsDto>>> {
    let target_season: Option<String> = match filter
        .season
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        Some(raw) => Some(normalize_season_label(raw)),
        None => {
            let (latest,): (Option<String>,) =
                sqlx::query_as("SELECT MAX(season) FROM nba_player_season_stats")
                    .fetch_one(&state.db)
                    .await?;
            latest
        }
    };

    let Some(season) = target_season else {
        return Ok(Json(Vec::new()));
    };

    let team = filter
        .team
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(normalize_nba_team_code);

    let current_season = full_season_label(season_start_year(Utc::now()));
    let join_current_injuries = season == current_season;

    let players = sqlx::query_as::<_, NbaPlayerStatsDto>(
        r#"
        SELECT
            p.season,
            p.nba_player_id,
            p.player_name,
            p.team_short_code,
            p.team_participant_id,
            p.gp,
            p.min,
            p.off_rating,
            p.def_rating,
            p.net_rating,
            p.pie,
            p.usg_pct,
            i.status AS injury_status,
            p.updated_at
        FROM nba_player_season_stats p
        LEFT JOIN nba_player_injuries i
            ON $3::BOOLEAN
           AND i.team_short_code = p.team_short_code
           AND LOWER(i.player_name) = LOWER(p.player_name)
        WHERE p.season = $1
          AND ($2::VARCHAR IS NULL OR p.team_short_code = $2)
        ORDER BY p.pie DESC NULLS LAST, p.min DESC, p.player_name ASC
        "#,
    )
    .bind(&season)
    .bind(team)
    .bind(join_current_injuries)
    .fetch_all(&state.db)
    .await?;

    Ok(Json(players))
}

/// Bieżący raport kontuzji i zawieszeń zawodników NBA (źródło: publiczne API ESPN).
///
/// Zwraca listę aktywnych wpisów posortowaną według drużyny i nazwiska zawodnika;
/// przydatne bezpośrednio jako wejście `missing_players` dla `calculate_missing_penalty()`.
#[utoipa::path(
    get,
    path = "/api/v1/basketball/injuries",
    tag = "Basketball",
    params(NbaInjuryFilter),
    responses(
        (status = 200, description = "Bieżąca lista kontuzji i zawieszeń NBA", body = [NbaPlayerInjuryDto]),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn list_nba_injuries(
    State(state): State<AppState>,
    Query(filter): Query<NbaInjuryFilter>,
) -> AppResult<Json<Vec<NbaPlayerInjuryDto>>> {
    let team = filter
        .team
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(normalize_nba_team_code);
    let statuses = parse_injury_status_filter(filter.status.as_deref());
    let has_status_filter = !statuses.is_empty();

    let injuries = sqlx::query_as::<_, NbaPlayerInjuryDto>(
        r#"
        SELECT
            espn_player_id,
            player_name,
            team_short_code,
            team_name,
            team_participant_id,
            status,
            raw_status,
            injury_type,
            return_date,
            short_comment,
            reported_at,
            updated_at
        FROM nba_player_injuries
        WHERE ($1::VARCHAR IS NULL OR team_short_code = $1)
          AND (NOT $2::BOOLEAN OR status = ANY($3))
        ORDER BY team_short_code ASC, player_name ASC
        "#,
    )
    .bind(team)
    .bind(has_status_filter)
    .bind(&statuses)
    .fetch_all(&state.db)
    .await?;

    Ok(Json(injuries))
}
