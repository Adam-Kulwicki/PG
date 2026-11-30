// src/auth/extractor.rs
//! Extractory Axum uwierzytelniające żądania REST na podstawie nagłówka `Authorization: Bearer <JWT>`.

use axum::{
    extract::FromRequestParts,
    http::{header::AUTHORIZATION, request::Parts},
};
use chrono::{DateTime, Utc};
use sqlx::FromRow;

use crate::{
    auth::jwt::{self, UserRole},
    error::AppError,
    state::AppState,
};

/// Zalogowany, aktywny użytkownik zweryfikowany na podstawie JWT oraz aktualnego stanu w PostgreSQL.
#[derive(Debug, Clone)]
pub struct AuthUser {
    pub id: i32,
    pub username: String,
    pub email: String,
    pub role: UserRole,
    /// Identyfikator bieżącego tokenu (używany w `POST /api/v1/auth/logout`).
    pub jti: String,
    /// Czas wygaśnięcia bieżącego tokenu (zapisywany w `revoked_tokens.expires_at`).
    pub token_expires_at: DateTime<Utc>,
}

/// Extractor wymagający aktywnego konta o roli `ADMIN` (w przeciwnym razie `403 FORBIDDEN`).
#[derive(Debug, Clone)]
pub struct AdminUser(pub AuthUser);

#[derive(Debug, FromRow)]
struct AuthUserRow {
    id: i32,
    username: String,
    email: String,
    role: String,
    is_active: bool,
    token_version: i32,
    is_revoked: bool,
}

/// Wyciąga token z nagłówka `Authorization: Bearer <token>` (schemat bez rozróżniania wielkości liter).
pub fn extract_bearer_token(header_value: &str) -> Option<&str> {
    let (scheme, token) = header_value.trim().split_once(' ')?;
    if !scheme.eq_ignore_ascii_case("bearer") {
        return None;
    }
    let token = token.trim();
    if token.is_empty() {
        None
    } else {
        Some(token)
    }
}

impl FromRequestParts<AppState> for AuthUser {
    type Rejection = AppError;

    async fn from_request_parts(
        parts: &mut Parts,
        state: &AppState,
    ) -> Result<Self, Self::Rejection> {
        let auth_header = parts
            .headers
            .get(AUTHORIZATION)
            .and_then(|value| value.to_str().ok())
            .ok_or_else(|| {
                AppError::Unauthorized("Wymagany nagłówek Authorization: Bearer <token>".into())
            })?;

        let token = extract_bearer_token(auth_header).ok_or_else(|| {
            AppError::Unauthorized(
                "Niepoprawny format nagłówka Authorization (oczekiwano: Bearer <token>)".into(),
            )
        })?;

        let claims = jwt::decode_token(&state.config.jwt_secret, token)?;
        let user_id = claims.user_id()?;
        let token_expires_at = DateTime::from_timestamp(claims.exp as i64, 0).ok_or_else(|| {
            AppError::Unauthorized("Nieprawidłowy czas wygaśnięcia tokenu".into())
        })?;

        // Jedno zapytanie SQL sprawdza jednocześnie istnienie konta, aktywność,
        // aktualną wersję tokenów (`token_version`) oraz brak `jti` w `revoked_tokens`.
        let row = sqlx::query_as::<_, AuthUserRow>(
            r#"
            SELECT
                u.id,
                u.username,
                u.email,
                u.role,
                u.is_active,
                u.token_version,
                EXISTS (
                    SELECT 1
                    FROM revoked_tokens rt
                    WHERE rt.jti = $2
                      AND rt.expires_at > NOW()
                ) AS is_revoked
            FROM users u
            WHERE u.id = $1
            "#,
        )
        .bind(user_id)
        .bind(&claims.jti)
        .fetch_optional(&state.db)
        .await?
        .ok_or_else(|| AppError::Unauthorized("Nieprawidłowy token autoryzacyjny".into()))?;

        if row.is_revoked || row.token_version != claims.token_version {
            return Err(AppError::Unauthorized(
                "Token został unieważniony – zaloguj się ponownie".to_string(),
            ));
        }

        if !row.is_active {
            return Err(AppError::Forbidden(
                "Konto użytkownika jest nieaktywne".to_string(),
            ));
        }

        let role = UserRole::parse(&row.role).ok_or_else(|| {
            AppError::Internal(format!(
                "Nieznana rola '{}' dla użytkownika ID {}",
                row.role, row.id
            ))
        })?;

        Ok(Self {
            id: row.id,
            username: row.username,
            email: row.email,
            role,
            jti: claims.jti,
            token_expires_at,
        })
    }
}

impl FromRequestParts<AppState> for AdminUser {
    type Rejection = AppError;

    async fn from_request_parts(
        parts: &mut Parts,
        state: &AppState,
    ) -> Result<Self, Self::Rejection> {
        let auth = AuthUser::from_request_parts(parts, state).await?;
        if auth.role != UserRole::Admin {
            return Err(AppError::Forbidden(
                "Wymagane uprawnienia administratora".to_string(),
            ));
        }
        Ok(Self(auth))
    }
}
