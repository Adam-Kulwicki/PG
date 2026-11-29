// src/auth/jwt.rs
//! Generowanie i weryfikacja tokenów JWT (`HS256`) z `jti` oraz `token_version`.

use std::fmt::Write as _;

use argon2::password_hash::rand_core::{OsRng, RngCore};
use chrono::Utc;
use jsonwebtoken::{Algorithm, DecodingKey, EncodingKey, Header, Validation};
use serde::{Deserialize, Serialize};

use crate::error::{AppError, AppResult};

/// Rola użytkownika w systemie (`USER` / `ADMIN`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "UPPERCASE")]
pub enum UserRole {
    User,
    Admin,
}

impl UserRole {
    pub fn parse(raw: &str) -> Option<Self> {
        match raw.trim().to_ascii_uppercase().as_str() {
            "USER" => Some(Self::User),
            "ADMIN" => Some(Self::Admin),
            _ => None,
        }
    }

    pub fn as_str(&self) -> &'static str {
        match self {
            Self::User => "USER",
            Self::Admin => "ADMIN",
        }
    }
}

/// Zawartość (payload) tokenu JWT wystawianego przez `/api/v1/auth/register` i `/api/v1/auth/login`.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Claims {
    /// Identyfikator użytkownika (zapisany jako napis zgodnie z RFC 7519).
    pub sub: String,
    /// Unikalny identyfikator tokenu JWT (używany przy dezaktywacji w tabeli `revoked_tokens`).
    pub jti: String,
    /// Nazwa użytkownika w momencie wystawienia tokenu.
    pub username: String,
    /// Rola użytkownika w momencie wystawienia tokenu (`"USER"` lub `"ADMIN"`).
    pub role: String,
    /// Wersja tokenów konta — podbijana przy zmianie hasła w celu unieważnienia starych sesji.
    pub token_version: i32,
    /// Czas wystawienia (Unix timestamp w sekundach).
    pub iat: usize,
    /// Czas wygaśnięcia (Unix timestamp w sekundach).
    pub exp: usize,
}

impl Claims {
    /// Parsuje `sub` do identyfikatora użytkownika (`i32`).
    pub fn user_id(&self) -> AppResult<i32> {
        self.sub.parse::<i32>().map_err(|_| {
            AppError::Unauthorized("Nieprawidłowy identyfikator w tokenie".to_string())
        })
    }
}

/// Generuje kryptograficznie losowy 128-bitowy identyfikator `jti` (32 znaki hex).
pub fn generate_jti() -> String {
    let mut bytes = [0u8; 16];
    OsRng.fill_bytes(&mut bytes);
    let mut out = String::with_capacity(32);
    for b in bytes {
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

/// Podpisuje nowy token JWT `HS256` i zwraca parę `(token, expires_in_secs)`.
pub fn encode_token(
    secret: &str,
    ttl_hours: u64,
    user_id: i32,
    username: &str,
    role: &str,
    token_version: i32,
) -> AppResult<(String, u64)> {
    let now = Utc::now().timestamp();
    if now < 0 {
        return Err(AppError::Internal(
            "Nieprawidłowy zegar systemowy podczas generowania tokenu JWT".to_string(),
        ));
    }
    let ttl_secs = ttl_hours.max(1).saturating_mul(3600);
    let iat = now as usize;
    let exp = (now as u64).saturating_add(ttl_secs) as usize;

    let claims = Claims {
        sub: user_id.to_string(),
        jti: generate_jti(),
        username: username.to_string(),
        role: role.to_string(),
        token_version,
        iat,
        exp,
    };

    let token = jsonwebtoken::encode(
        &Header::new(Algorithm::HS256),
        &claims,
        &EncodingKey::from_secret(secret.as_bytes()),
    )
    .map_err(|err| AppError::Internal(format!("Nie udało się podpisać tokenu JWT: {err}")))?;

    Ok((token, ttl_secs))
}

/// Weryfikuje podpis `HS256`, czas wygaśnięcia `exp` oraz obecność wymaganych pól `Claims`.
pub fn decode_token(secret: &str, token: &str) -> AppResult<Claims> {
    let mut validation = Validation::new(Algorithm::HS256);
    validation.validate_exp = true;
    validation.leeway = 0;
    validation.set_required_spec_claims(&["exp", "sub"]);

    let data = jsonwebtoken::decode::<Claims>(
        token,
        &DecodingKey::from_secret(secret.as_bytes()),
        &validation,
    )
    .map_err(|_| AppError::Unauthorized("Nieprawidłowy lub wygasły token autoryzacyjny".into()))?;

    if data.claims.jti.trim().is_empty() {
        return Err(AppError::Unauthorized(
            "Token autoryzacyjny nie zawiera identyfikatora jti".to_string(),
        ));
    }
    let _ = data.claims.user_id()?;

    Ok(data.claims)
}
