// src/api/auth.rs
//! Rejestracja, logowanie, wylogowanie (dezaktywacja tokenu JWT), profil `/me` i zmiana hasła.

use std::fmt;

use axum::{
    extract::State,
    http::StatusCode,
    routing::{get, post},
    Json, Router,
};
use serde::{Deserialize, Serialize};
use utoipa::ToSchema;

use crate::{
    auth::{
        self,
        password::{MAX_PASSWORD_LEN, MIN_PASSWORD_LEN},
        AuthUser,
    },
    error::{map_db_unique_error, AppError, AppResult},
    models::user::{User, UserProfileDto},
    state::AppState,
};

/// Trasy: `/register`, `/login`, `/me`, `/logout`, `/change-password`.
pub fn router() -> Router<AppState> {
    Router::new()
        .route("/register", post(register))
        .route("/login", post(login))
        .route("/me", get(me))
        .route("/logout", post(logout))
        .route("/change-password", post(change_password))
}

/// Payload rejestracji nowego użytkownika (`POST /api/v1/auth/register`).
#[derive(Deserialize, ToSchema)]
pub struct RegisterRequestDto {
    /// Unikalna nazwa użytkownika (`3..=40` znaków ASCII: litery, cyfry, `_`, `-`).
    #[schema(example = "jan_typer")]
    pub username: String,
    /// Unikalny adres email (zapisywany małymi literami).
    #[schema(example = "jan@example.com")]
    pub email: String,
    /// Hasło w postaci jawnej (`8..=128` znaków; w bazie zapisywany jest wyłącznie hash Argon2id).
    #[schema(example = "SilneHaslo123!")]
    pub password: String,
}

impl fmt::Debug for RegisterRequestDto {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("RegisterRequestDto")
            .field("username", &self.username)
            .field("email", &self.email)
            .field("password", &"[REDACTED]")
            .finish()
    }
}

/// Payload logowania użytkownika (`POST /api/v1/auth/login`).
#[derive(Deserialize, ToSchema)]
pub struct LoginRequestDto {
    /// Nazwa użytkownika (`username`) albo adres `email` (bez rozróżniania wielkości liter).
    #[schema(example = "jan_typer")]
    pub identifier: String,
    /// Hasło użytkownika.
    #[schema(example = "SilneHaslo123!")]
    pub password: String,
}

impl fmt::Debug for LoginRequestDto {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("LoginRequestDto")
            .field("identifier", &self.identifier)
            .field("password", &"[REDACTED]")
            .finish()
    }
}

/// Payload zmiany hasła (`POST /api/v1/auth/change-password`).
#[derive(Deserialize, ToSchema)]
pub struct ChangePasswordRequestDto {
    /// Obecne hasło użytkownika.
    #[schema(example = "SilneHaslo123!")]
    pub current_password: String,
    /// Nowe hasło (`8..=128` znaków, różne od obecnego).
    #[schema(example = "NoweSilneHaslo456!")]
    pub new_password: String,
}

impl fmt::Debug for ChangePasswordRequestDto {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("ChangePasswordRequestDto")
            .field("current_password", &"[REDACTED]")
            .field("new_password", &"[REDACTED]")
            .finish()
    }
}

/// Odpowiedź po pomyślnej rejestracji lub logowaniu zawierająca token JWT `Bearer`.
#[derive(Debug, Serialize, ToSchema)]
pub struct AuthResponse {
    /// Token dostępu JWT (`HS256`) przekazywany w nagłówku `Authorization: Bearer <token>`.
    #[schema(example = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...")]
    pub access_token: String,
    /// Typ tokenu — zawsze `"Bearer"`.
    #[schema(example = "Bearer")]
    pub token_type: String,
    /// Czas ważności tokenu w sekundach (domyślnie `86400` = 24 godziny).
    #[schema(example = 86400)]
    pub expires_in: u64,
    /// Profil uwierzytelnionego użytkownika.
    pub user: UserProfileDto,
}

/// Rejestracja nowego konta typera.
///
/// Waliduje `username`, `email` i hasło (`8..=128` znaków), hashuje hasło algorytmem **Argon2id**
/// w puli wątków blokujących, nadaje początkowy kapitał po stronie serwera (`USER_INITIAL_BANKROLL`)
/// oraz zwraca gotowy token JWT `Bearer`.
#[utoipa::path(
    post,
    path = "/api/v1/auth/register",
    tag = "Auth",
    request_body = RegisterRequestDto,
    responses(
        (status = 201, description = "Konto utworzone i zalogowane", body = AuthResponse),
        (status = 400, description = "Niepoprawny username, email lub hasło", body = crate::error::ErrorResponse),
        (status = 409, description = "Nazwa użytkownika lub email jest już zajęty", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych lub serwera", body = crate::error::ErrorResponse)
    )
)]
pub async fn register(
    State(state): State<AppState>,
    Json(payload): Json<RegisterRequestDto>,
) -> AppResult<(StatusCode, Json<AuthResponse>)> {
    let username = auth::validate_username(&payload.username)?;
    let email = auth::validate_email(&payload.email)?;
    auth::validate_password(&payload.password)?;

    let password_hash = auth::hash_password(payload.password).await?;
    let initial_bankroll = state.config.user_initial_bankroll;

    let user = sqlx::query_as::<_, User>(
        r#"
        INSERT INTO users (username, email, password_hash, initial_bankroll, current_bankroll, last_login_at)
        VALUES ($1, $2, $3, $4, $4, NOW())
        RETURNING *
        "#,
    )
    .bind(&username)
    .bind(&email)
    .bind(&password_hash)
    .bind(initial_bankroll)
    .fetch_one(&state.db)
    .await
    .map_err(map_db_unique_error)?;

    let (access_token, expires_in) = auth::encode_token(
        &state.config.jwt_secret,
        state.config.jwt_ttl_hours,
        user.id,
        &user.username,
        &user.role,
        user.token_version,
    )?;

    tracing::info!(user_id = user.id, username = %user.username, "Zarejestrowano nowego użytkownika");

    Ok((
        StatusCode::CREATED,
        Json(AuthResponse {
            access_token,
            token_type: "Bearer".to_string(),
            expires_in,
            user: user.into(),
        }),
    ))
}

/// Logowanie użytkownika po nazwie użytkownika lub adresie email.
///
/// Weryfikuje hasło względem hasha **Argon2id** (dla nieistniejącego konta wykonuje dummy-weryfikację
/// wyrównującą czas odpowiedzi), aktualizuje `last_login_at` i zwraca token JWT `Bearer`.
#[utoipa::path(
    post,
    path = "/api/v1/auth/login",
    tag = "Auth",
    request_body = LoginRequestDto,
    responses(
        (status = 200, description = "Zalogowano pomyślnie", body = AuthResponse),
        (status = 400, description = "Brak pola identifier lub hasła", body = crate::error::ErrorResponse),
        (status = 401, description = "Nieprawidłowy login/email lub hasło", body = crate::error::ErrorResponse),
        (status = 403, description = "Konto użytkownika jest nieaktywne", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych lub serwera", body = crate::error::ErrorResponse)
    )
)]
pub async fn login(
    State(state): State<AppState>,
    Json(payload): Json<LoginRequestDto>,
) -> AppResult<Json<AuthResponse>> {
    let identifier = payload.identifier.trim();
    if identifier.is_empty() || payload.password.is_empty() {
        return Err(AppError::BadRequest(
            "Podaj nazwę użytkownika lub adres email oraz hasło".to_string(),
        ));
    }

    if payload.password.chars().count() > MAX_PASSWORD_LEN {
        return Err(AppError::Unauthorized(
            "Nieprawidłowy login/email lub hasło".to_string(),
        ));
    }

    let maybe_user = sqlx::query_as::<_, User>(
        r#"
        SELECT *
        FROM users
        WHERE LOWER(username) = LOWER($1) OR LOWER(email) = LOWER($1)
        LIMIT 1
        "#,
    )
    .bind(identifier)
    .fetch_optional(&state.db)
    .await?;

    let Some(user) = maybe_user else {
        auth::verify_dummy_password(payload.password).await;
        return Err(AppError::Unauthorized(
            "Nieprawidłowy login/email lub hasło".to_string(),
        ));
    };

    let valid = auth::verify_password(payload.password, user.password_hash.clone()).await?;
    if !valid {
        return Err(AppError::Unauthorized(
            "Nieprawidłowy login/email lub hasło".to_string(),
        ));
    }

    if !user.is_active {
        return Err(AppError::Forbidden(
            "Konto użytkownika jest nieaktywne".to_string(),
        ));
    }

    let user = sqlx::query_as::<_, User>(
        "UPDATE users SET last_login_at = NOW(), updated_at = NOW() WHERE id = $1 RETURNING *",
    )
    .bind(user.id)
    .fetch_one(&state.db)
    .await?;

    let (access_token, expires_in) = auth::encode_token(
        &state.config.jwt_secret,
        state.config.jwt_ttl_hours,
        user.id,
        &user.username,
        &user.role,
        user.token_version,
    )?;

    tracing::info!(user_id = user.id, username = %user.username, "Użytkownik zalogowany");

    Ok(Json(AuthResponse {
        access_token,
        token_type: "Bearer".to_string(),
        expires_in,
        user: user.into(),
    }))
}

/// Profil i aktualne saldo zalogowanego użytkownika.
#[utoipa::path(
    get,
    path = "/api/v1/auth/me",
    tag = "Auth",
    security(("bearer_auth" = [])),
    responses(
        (status = 200, description = "Profil aktualnie zalogowanego użytkownika", body = UserProfileDto),
        (status = 401, description = "Brak, nieprawidłowy, wygasły lub unieważniony token JWT", body = crate::error::ErrorResponse),
        (status = 403, description = "Konto użytkownika jest nieaktywne", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn me(
    State(state): State<AppState>,
    auth_user: AuthUser,
) -> AppResult<Json<UserProfileDto>> {
    let user = sqlx::query_as::<_, User>("SELECT * FROM users WHERE id = $1")
        .bind(auth_user.id)
        .fetch_optional(&state.db)
        .await?
        .ok_or_else(|| AppError::Unauthorized("Konto użytkownika nie istnieje".to_string()))?;

    Ok(Json(user.into()))
}

/// Wylogowanie z natychmiastową dezaktywacją bieżącego tokenu JWT po stronie serwera.
///
/// Zapisuje identyfikator `jti` tokenu w tabeli `revoked_tokens` (idempotentnie) i usuwa
/// przeterminowane wpisy (`expires_at <= NOW()`). Kolejne żądania z tym samym tokenem zwrócą `401`.
#[utoipa::path(
    post,
    path = "/api/v1/auth/logout",
    tag = "Auth",
    security(("bearer_auth" = [])),
    responses(
        (status = 204, description = "Token został dezaktywowany"),
        (status = 401, description = "Brak, nieprawidłowy, wygasły lub już unieważniony token JWT", body = crate::error::ErrorResponse),
        (status = 403, description = "Konto użytkownika jest nieaktywne", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych", body = crate::error::ErrorResponse)
    )
)]
pub async fn logout(State(state): State<AppState>, auth_user: AuthUser) -> AppResult<StatusCode> {
    sqlx::query(
        r#"
        INSERT INTO revoked_tokens (jti, user_id, expires_at)
        VALUES ($1, $2, $3)
        ON CONFLICT (jti) DO NOTHING
        "#,
    )
    .bind(&auth_user.jti)
    .bind(auth_user.id)
    .bind(auth_user.token_expires_at)
    .execute(&state.db)
    .await?;

    // Leniwe sprzątanie wygasłych wpisów utrzymuje mały rozmiar tabeli bez osobnego crona.
    if let Err(err) = sqlx::query("DELETE FROM revoked_tokens WHERE expires_at <= NOW()")
        .execute(&state.db)
        .await
    {
        tracing::warn!("Nie udało się wyczyścić przeterminowanych wpisów revoked_tokens: {err}");
    }

    tracing::info!(
        user_id = auth_user.id,
        "Użytkownik wylogowany (token dezaktywowany)"
    );

    Ok(StatusCode::NO_CONTENT)
}

/// Zmiana hasła zalogowanego użytkownika z unieważnieniem wszystkich dotychczasowych tokenów.
///
/// Wymaga podania obecnego hasła oraz nowego hasła (`8..=128` znaków). Po zmianie hasła zwiększa
/// `token_version`, dzięki czemu wszystkie wcześniej wystawione tokeny JWT tracą ważność.
#[utoipa::path(
    post,
    path = "/api/v1/auth/change-password",
    tag = "Auth",
    security(("bearer_auth" = [])),
    request_body = ChangePasswordRequestDto,
    responses(
        (status = 204, description = "Hasło zmienione; wszystkie dotychczasowe tokeny zostały unieważnione"),
        (status = 400, description = "Nowe hasło nie spełnia wymagań długości lub jest identyczne z obecnym", body = crate::error::ErrorResponse),
        (status = 401, description = "Nieprawidłowe obecne hasło lub nieważny token JWT", body = crate::error::ErrorResponse),
        (status = 403, description = "Konto użytkownika jest nieaktywne", body = crate::error::ErrorResponse),
        (status = 500, description = "Błąd bazy danych lub serwera", body = crate::error::ErrorResponse)
    )
)]
pub async fn change_password(
    State(state): State<AppState>,
    auth_user: AuthUser,
    Json(payload): Json<ChangePasswordRequestDto>,
) -> AppResult<StatusCode> {
    if payload.current_password.is_empty() {
        return Err(AppError::BadRequest("Podaj obecne hasło".to_string()));
    }
    if payload.current_password.chars().count() > MAX_PASSWORD_LEN {
        return Err(AppError::Unauthorized(
            "Obecne hasło jest nieprawidłowe".to_string(),
        ));
    }
    auth::validate_password(&payload.new_password)?;
    if payload.current_password == payload.new_password {
        return Err(AppError::BadRequest(format!(
            "Nowe hasło musi mieć {MIN_PASSWORD_LEN}..={MAX_PASSWORD_LEN} znaków i różnić się od obecnego"
        )));
    }

    let (current_hash,): (String,) =
        sqlx::query_as("SELECT password_hash FROM users WHERE id = $1")
            .bind(auth_user.id)
            .fetch_optional(&state.db)
            .await?
            .ok_or_else(|| AppError::Unauthorized("Konto użytkownika nie istnieje".to_string()))?;

    let valid = auth::verify_password(payload.current_password, current_hash).await?;
    if !valid {
        return Err(AppError::Unauthorized(
            "Obecne hasło jest nieprawidłowe".to_string(),
        ));
    }

    let new_hash = auth::hash_password(payload.new_password).await?;

    let mut tx = state.db.begin().await?;
    sqlx::query(
        r#"
        UPDATE users
        SET password_hash = $2,
            token_version = token_version + 1,
            updated_at = NOW()
        WHERE id = $1
        "#,
    )
    .bind(auth_user.id)
    .bind(&new_hash)
    .execute(&mut *tx)
    .await?;

    // Dotychczasowe wpisy w revoked_tokens dla tego konta są już zbędne dzięki podbiciu token_version.
    sqlx::query("DELETE FROM revoked_tokens WHERE user_id = $1")
        .bind(auth_user.id)
        .execute(&mut *tx)
        .await?;

    tx.commit().await?;

    tracing::info!(
        user_id = auth_user.id,
        "Hasło użytkownika zmienione (unieważniono poprzednie tokeny)"
    );

    Ok(StatusCode::NO_CONTENT)
}
