// src/api/users.rs
//! Ranking ludzkich typerów, stawianie kuponów przez REST oraz historia zakładów użytkowników.

use axum::{
    extract::{Path, Query, State},
    http::StatusCode,
    routing::get,
    Json, Router,
};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use utoipa::{IntoParams, ToSchema};

use crate::{
    auth::{AdminUser, AuthUser},
    domain::betting_exchange,
    error::{AppError, AppResult},
    models::user::{UserBet, UserLeaderboardEntryDto},
    state::AppState,
};

/// Maksymalna liczba kuponów zwracana w pojedynczej odpowiedzi `GET /api/v1/users/*/bets`.
pub const MAX_USER_BETS_LIMIT: i64 = 500;

/// Trasy: `/leaderboard`, `/me/bets` (GET/POST) oraz `/{id}/bets` (wyłącznie ADMIN).
pub fn router() -> Router<AppState> {
    Router::new()
        .route("/leaderboard", get(get_users_leaderboard))
        .route("/me/bets", get(get_my_bets).post(place_my_bet))
        .route("/{id}/bets", get(get_user_bets_by_id))
}

/// Payload postawienia kuponu przez zalogowanego typera (`POST /api/v1/users/me/bets`).
#[derive(Debug, Deserialize, ToSchema)]
pub struct PlaceUserBetDto {
    /// Identyfikator nadchodzącego meczu (`SCHEDULED`) posiadającego kurs `MARKET_AVG`.
    #[schema(example = 4)]
    pub match_id: i32,
    /// Typ zakładu: `"HOME"`, `"DRAW"` lub `"AWAY"` (wielkość liter bez znaczenia).
    #[schema(example = "HOME")]
    pub selection: String,
    /// Stawka zakładu (`> 0`, maksymalnie 2 miejsca po przecinku).
    #[schema(example = 50.00)]
    pub stake: Decimal,
    /// Opcjonalna notatka gracza do kuponu (maks. 500 znaków).
    #[schema(example = "Gospodarze wygrali 5 ostatnich meczów u siebie")]
    pub note: Option<String>,
}

/// Odpowiedź po przyjęciu kuponu użytkownika (`POST /api/v1/users/me/bets`).
#[derive(Debug, Serialize, ToSchema)]
pub struct PlacedUserBetResponse {
    /// Zapisany kupon z zamrożonym kursem `odds_taken` i wyliczonym `expected_value`.
    pub bet: UserBet,
    /// Nowe saldo portfela po odjęciu stawki.
    #[schema(example = 950.00)]
    pub new_bankroll: Decimal,
}

/// Opcjonalne parametry filtrowania i paginacji historii kuponów użytkownika.
#[derive(Debug, Deserialize, IntoParams)]
#[into_params(parameter_in = Query)]
pub struct UserBetsQuery {
    /// Opcjonalny filtr statusu kuponu: `"PENDING"`, `"WON"`, `"LOST"` lub `"VOID"`.
    #[param(example = "PENDING")]
    pub status: Option<String>,
    /// Maksymalna liczba wyników na stronę (przycinana do `1..=500`; brak parametru zwraca wszystkie).
    #[param(example = 50)]
    pub limit: Option<i64>,
    /// Przesunięcie wyników do paginacji (domyślnie `0`, wartości ujemne sprowadzane do `0`).
    #[param(example = 0)]
    pub offset: Option<i64>,
}

/// Waliduje opcjonalny filtr statusu kuponu i normalizuje go do wielkich liter.
fn normalize_bet_status(raw: Option<String>) -> AppResult<Option<String>> {
    let Some(s) = raw
        .map(|v| v.trim().to_ascii_uppercase())
        .filter(|v| !v.is_empty())
    else {
        return Ok(None);
    };
    match s.as_str() {
        "PENDING" | "WON" | "LOST" | "VOID" => Ok(Some(s)),
        other => Err(AppError::BadRequest(format!(
            "Nieznany status kuponu '{other}' (dozwolone: PENDING, WON, LOST, VOID)"
        ))),
    }
}

/// Normalizuje paginację kuponów użytkownika (`limit` w `1..=500`, `offset >= 0`).
fn normalize_bets_pagination(limit: Option<i64>, offset: Option<i64>) -> (Option<i64>, i64) {
    (
        limit.map(|l| l.clamp(1, MAX_USER_BETS_LIMIT)),
        offset.unwrap_or(0).max(0),
    )
}

async fn fetch_user_bets(
    state: &AppState,
    user_id: i32,
    query: UserBetsQuery,
) -> AppResult<Vec<UserBet>> {
    let status = normalize_bet_status(query.status)?;
    let (limit, offset) = normalize_bets_pagination(query.limit, query.offset);

    let bets = sqlx::query_as::<_, UserBet>(
        r#"
        SELECT *
        FROM user_bets
        WHERE user_id = $1
          AND ($2::VARCHAR IS NULL OR status = $2)
        ORDER BY placed_at DESC, id DESC
        LIMIT $3 OFFSET $4
        "#,
    )
    .bind(user_id)
    .bind(status)
    .bind(limit)
    .bind(offset)
    .fetch_all(&state.db)
    .await?;

    Ok(bets)
}

/// Publiczny ranking najlepszych ludzkich typerów (leaderboard).
///
/// Zwraca aktywnych użytkowników (`is_active = TRUE`, także z `0` zakładami) posortowanych malejąco
/// według `current_bankroll`, wraz z zyskiem netto, ROI % i liczbą wygranych kuponów.
/// Odpowiedź nigdy nie ujawnia adresu `email` ani danych uwierzytelniających.
#[utoipa::path(
    get,
    path = "/api/v1/users/leaderboard",
    tag = "Users",
    responses(
        (status = 200, description = "Ranking aktywnych typerów posortowany malejąco wg salda", body = [UserLeaderboardEntryDto]),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn get_users_leaderboard(
    State(state): State<AppState>,
) -> AppResult<Json<Vec<UserLeaderboardEntryDto>>> {
    let leaderboard = sqlx::query_as::<_, UserLeaderboardEntryDto>(
        r#"
        SELECT
            u.id,
            u.username,
            u.initial_bankroll,
            u.current_bankroll,
            (u.current_bankroll - u.initial_bankroll) AS total_profit,
            ROUND(((u.current_bankroll - u.initial_bankroll) / NULLIF(u.initial_bankroll, 0)) * 100, 2) AS roi_pct,
            COUNT(b.id) AS total_bets,
            COUNT(b.id) FILTER (WHERE b.status = 'WON') AS won_bets
        FROM users u
        LEFT JOIN user_bets b ON b.user_id = u.id
        WHERE u.is_active = TRUE
        GROUP BY u.id
        ORDER BY u.current_bankroll DESC, u.id ASC
        "#,
    )
    .fetch_all(&state.db)
    .await?;

    Ok(Json(leaderboard))
}

/// Postawienie zakładu przez zalogowanego typera.
///
/// Przyjmuje zakład w transakcji ACID PostgreSQL (`SELECT ... FOR UPDATE` na portfelu użytkownika)
/// wyłącznie na nierozpoczęty mecz o statusie `SCHEDULED` z dostępnym kursem `MARKET_AVG`.
/// Jeden użytkownik może postawić maksymalnie 1 zakład na ten sam mecz.
#[utoipa::path(
    post,
    path = "/api/v1/users/me/bets",
    tag = "Users",
    security(("bearer_auth" = [])),
    request_body = PlaceUserBetDto,
    responses(
        (status = 201, description = "Zakład przyjęty pomyślnie", body = PlacedUserBetResponse),
        (status = 400, description = "Niepoprawna stawka, typ zakładu lub zbyt długa notatka", body = crate::error::ErrorResponse),
        (status = 401, description = "Brak lub nieważny token JWT", body = crate::error::ErrorResponse),
        (status = 403, description = "Konto użytkownika jest nieaktywne", body = crate::error::ErrorResponse),
        (status = 404, description = "Mecz nie istnieje", body = crate::error::ErrorResponse),
        (status = 409, description = "Zakład odrzucony (mecz rozpoczęty/zakończony, brak kursu lub duplikat)", body = crate::error::ErrorResponse),
        (status = 422, description = "Niewystarczające środki w portfelu", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn place_my_bet(
    State(state): State<AppState>,
    auth_user: AuthUser,
    Json(payload): Json<PlaceUserBetDto>,
) -> AppResult<(StatusCode, Json<PlacedUserBetResponse>)> {
    let placed = betting_exchange::place_user_bet(
        &state,
        auth_user.id,
        payload.match_id,
        &payload.selection,
        payload.stake,
        payload.note,
    )
    .await?;

    Ok((
        StatusCode::CREATED,
        Json(PlacedUserBetResponse {
            bet: placed.bet,
            new_bankroll: placed.new_bankroll,
        }),
    ))
}

/// Historia zakładów aktualnie zalogowanego użytkownika (od najnowszych).
#[utoipa::path(
    get,
    path = "/api/v1/users/me/bets",
    tag = "Users",
    security(("bearer_auth" = [])),
    params(UserBetsQuery),
    responses(
        (status = 200, description = "Lista kuponów zalogowanego użytkownika", body = [UserBet]),
        (status = 400, description = "Niepoprawny parametr status", body = crate::error::ErrorResponse),
        (status = 401, description = "Brak lub nieważny token JWT", body = crate::error::ErrorResponse),
        (status = 403, description = "Konto użytkownika jest nieaktywne", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn get_my_bets(
    State(state): State<AppState>,
    auth_user: AuthUser,
    Query(query): Query<UserBetsQuery>,
) -> AppResult<Json<Vec<UserBet>>> {
    let bets = fetch_user_bets(&state, auth_user.id, query).await?;
    Ok(Json(bets))
}

/// Historia zakładów wybranego użytkownika po `id` (wyłącznie dla roli `ADMIN`).
#[utoipa::path(
    get,
    path = "/api/v1/users/{id}/bets",
    tag = "Users",
    security(("bearer_auth" = [])),
    params(
        ("id" = i32, Path, description = "Identyfikator użytkownika", example = 1),
        UserBetsQuery
    ),
    responses(
        (status = 200, description = "Lista kuponów wskazanego użytkownika", body = [UserBet]),
        (status = 400, description = "Niepoprawny parametr status", body = crate::error::ErrorResponse),
        (status = 401, description = "Brak lub nieważny token JWT", body = crate::error::ErrorResponse),
        (status = 403, description = "Wymagane uprawnienia administratora (rola ADMIN)", body = crate::error::ErrorResponse),
        (status = 404, description = "Użytkownik o podanym ID nie istnieje", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn get_user_bets_by_id(
    State(state): State<AppState>,
    _admin: AdminUser,
    Path(user_id): Path<i32>,
    Query(query): Query<UserBetsQuery>,
) -> AppResult<Json<Vec<UserBet>>> {
    let exists: Option<(i32,)> = sqlx::query_as("SELECT id FROM users WHERE id = $1")
        .bind(user_id)
        .fetch_optional(&state.db)
        .await?;
    if exists.is_none() {
        return Err(AppError::NotFound(format!(
            "Użytkownik o ID {user_id} nie istnieje"
        )));
    }

    let bets = fetch_user_bets(&state, user_id, query).await?;
    Ok(Json(bets))
}
