// src/error.rs
//! Globalny typ błędu aplikacji i jego mapowanie na odpowiedzi HTTP w formacie JSON.

use axum::{
    http::StatusCode,
    response::{IntoResponse, Response},
    Json,
};
use serde::Serialize;
use thiserror::Error;
use utoipa::ToSchema;

/// Standardowa odpowiedź błędu zwracana przez REST API.
#[derive(Debug, Serialize, ToSchema)]
pub struct ErrorResponse {
    /// Czytelny opis przyczyny błędu.
    #[schema(example = "Mecz o ID 999 nie istnieje")]
    pub error: String,
    /// Maszynowy kod błędu (`BAD_REQUEST`, `UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `CONFLICT`,
    /// `BET_REJECTED`, `INSUFFICIENT_FUNDS`, `DATABASE_ERROR`, `INTERNAL_ERROR`, `EXTERNAL_API_ERROR`, `EXTERNAL_DATA_ERROR`).
    #[schema(example = "NOT_FOUND")]
    pub code: String,
}

/// Wszystkie błędy, które mogą wystąpić w handlerach REST, WebSocket i logice domenowej.
#[derive(Error, Debug)]
pub enum AppError {
    /// Błąd SQLx (zapytanie, połączenie, transakcja) – klientowi zwracamy ogólny komunikat.
    #[error("Błąd bazy danych: {0}")]
    Database(#[from] sqlx::Error),

    /// Błąd komunikacji z zewnętrznym dostawcą danych (reqwest).
    #[error("Błąd zewnętrznego API: {0}")]
    ExternalApi(#[from] reqwest::Error),

    /// Zewnętrzny dostawca zwrócił dane w nieoczekiwanym formacie (nie da się ich sparsować).
    #[error("Nieprawidłowe dane z zewnętrznego źródła: {0}")]
    ExternalData(String),

    /// Żądany zasób (mecz, agent, użytkownik) nie istnieje.
    #[error("Nie znaleziono zasobu: {0}")]
    NotFound(String),

    /// Stawka przekracza saldo portfela.
    #[error("Niewystarczające środki w portfelu (wymagane: {required}, dostępne: {available})")]
    InsufficientFunds { required: String, available: String },

    /// Zakład odrzucony regułami giełdy (np. mecz już trwa, duplikat zakładu).
    #[error("Nie można obstawić tego meczu: {0}")]
    BetRejected(String),

    /// Niepoprawne dane wejściowe od klienta.
    #[error("Nieprawidłowe dane wejściowe: {0}")]
    BadRequest(String),

    /// Błędne lub brakujące uwierzytelnienie (np. zły `api_key`, brak/błędny/unieważniony token JWT).
    #[error("Brak autoryzacji: {0}")]
    Unauthorized(String),

    /// Uwierzytelnione konto nie ma wymaganych uprawnień lub zostało dezaktywowane.
    #[error("Brak uprawnień: {0}")]
    Forbidden(String),

    /// Operacja koliduje z aktualnym stanem (np. zajęty login/email, backtest już trwa).
    #[error("Konflikt: {0}")]
    Conflict(String),

    /// Wewnętrzny błąd serwera (np. nieoczekiwany błąd hashowania/JWT).
    #[error("Wewnętrzny błąd serwera: {0}")]
    Internal(String),
}

/// Zamienia błąd na odpowiedź `{"error": ..., "code": ...}` z odpowiednim kodem HTTP.
impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        let (status, error_code, message) = match &self {
            AppError::Database(err) => {
                // Pełny błąd SQL trafia tylko do logów, a klient dostaje ogólny komunikat.
                tracing::error!("SQLx error: {:?}", err);
                (
                    StatusCode::INTERNAL_SERVER_ERROR,
                    "DATABASE_ERROR",
                    "Wystąpił wewnętrzny błąd bazy danych".to_string(),
                )
            }
            AppError::ExternalApi(err) => {
                tracing::error!("Reqwest error: {:?}", err);
                (
                    StatusCode::BAD_GATEWAY,
                    "EXTERNAL_API_ERROR",
                    "Błąd komunikacji z zewnętrznym dostawcą danych sportowych".to_string(),
                )
            }
            AppError::ExternalData(msg) => {
                tracing::error!("Błąd formatu danych zewnętrznych: {}", msg);
                (
                    StatusCode::BAD_GATEWAY,
                    "EXTERNAL_DATA_ERROR",
                    "Zewnętrzny dostawca zwrócił dane w nieoczekiwanym formacie".to_string(),
                )
            }
            AppError::NotFound(msg) => (StatusCode::NOT_FOUND, "NOT_FOUND", msg.clone()),
            AppError::InsufficientFunds { .. } => (
                StatusCode::UNPROCESSABLE_ENTITY,
                "INSUFFICIENT_FUNDS",
                self.to_string(),
            ),
            AppError::BetRejected(msg) => (StatusCode::CONFLICT, "BET_REJECTED", msg.clone()),
            AppError::BadRequest(msg) => (StatusCode::BAD_REQUEST, "BAD_REQUEST", msg.clone()),
            AppError::Unauthorized(msg) => (StatusCode::UNAUTHORIZED, "UNAUTHORIZED", msg.clone()),
            AppError::Forbidden(msg) => (StatusCode::FORBIDDEN, "FORBIDDEN", msg.clone()),
            AppError::Conflict(msg) => (StatusCode::CONFLICT, "CONFLICT", msg.clone()),
            AppError::Internal(msg) => {
                tracing::error!("Internal error: {}", msg);
                (
                    StatusCode::INTERNAL_SERVER_ERROR,
                    "INTERNAL_ERROR",
                    "Wystąpił wewnętrzny błąd serwera".to_string(),
                )
            }
        };

        let body = Json(ErrorResponse {
            error: message,
            code: error_code.to_string(),
        });

        (status, body).into_response()
    }
}

/// Zamienia błąd unikalności PostgreSQL (`SQLSTATE 23505`) dla znanych indeksów użytkowników
/// i kuponów na czytelny błąd `409 Conflict` / `409 BET_REJECTED`; pozostałe błędy pozostawia jako `Database`.
pub fn map_db_unique_error(err: sqlx::Error) -> AppError {
    if let Some(db_err) = err.as_database_error() {
        if db_err.code().as_deref() == Some("23505") {
            match db_err.constraint() {
                Some("idx_users_username_lower") => {
                    return AppError::Conflict("Nazwa użytkownika jest już zajęta".to_string());
                }
                Some("idx_users_email_lower") => {
                    return AppError::Conflict("Adres email jest już zarejestrowany".to_string());
                }
                Some("user_bets_user_id_match_id_key") => {
                    return AppError::BetRejected(
                        "użytkownik postawił już zakład na ten mecz".to_string(),
                    );
                }
                _ => {}
            }
        }
    }
    AppError::Database(err)
}

/// Skrót `Result` z błędem `AppError`, używany w sygnaturach handlerów i funkcji domenowych.
pub type AppResult<T> = Result<T, AppError>;
