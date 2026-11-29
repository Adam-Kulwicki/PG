// src/auth/password.rs
//! Walidacja danych logowania/rejestracji oraz hashowanie haseł algorytmem Argon2id.

use std::sync::OnceLock;

use argon2::{
    password_hash::{rand_core::OsRng, PasswordHash, PasswordHasher, PasswordVerifier, SaltString},
    Argon2,
};

use crate::error::{AppError, AppResult};

pub const MIN_USERNAME_LEN: usize = 3;
pub const MAX_USERNAME_LEN: usize = 40;
pub const MAX_EMAIL_LEN: usize = 255;
pub const MIN_PASSWORD_LEN: usize = 8;
pub const MAX_PASSWORD_LEN: usize = 128;

/// Waliduje i przycina nazwę użytkownika (`3..=40` znaków ASCII: litery, cyfry, `_`, `-`).
/// Brak znaku `@` gwarantuje jednoznaczne rozróżnienie loginu od adresu email przy logowaniu.
pub fn validate_username(raw: &str) -> AppResult<String> {
    let trimmed = raw.trim();
    if trimmed.len() < MIN_USERNAME_LEN || trimmed.len() > MAX_USERNAME_LEN {
        return Err(AppError::BadRequest(format!(
            "Nazwa użytkownika musi mieć od {MIN_USERNAME_LEN} do {MAX_USERNAME_LEN} znaków"
        )));
    }
    if !trimmed
        .bytes()
        .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    {
        return Err(AppError::BadRequest(
            "Nazwa użytkownika może zawierać wyłącznie litery ASCII, cyfry oraz znaki '_' i '-'"
                .to_string(),
        ));
    }
    Ok(trimmed.to_string())
}

/// Waliduje i normalizuje adres email do małych liter.
pub fn validate_email(raw: &str) -> AppResult<String> {
    let normalized = raw.trim().to_ascii_lowercase();
    if normalized.is_empty() || normalized.len() > MAX_EMAIL_LEN {
        return Err(AppError::BadRequest(format!(
            "Adres email nie może być pusty ani dłuższy niż {MAX_EMAIL_LEN} znaków"
        )));
    }
    if normalized.chars().any(char::is_whitespace) {
        return Err(AppError::BadRequest(
            "Adres email nie może zawierać białych znaków".to_string(),
        ));
    }

    let mut parts = normalized.split('@');
    let (Some(local), Some(domain), None) = (parts.next(), parts.next(), parts.next()) else {
        return Err(AppError::BadRequest(
            "Niepoprawny format adresu email".to_string(),
        ));
    };

    if local.is_empty()
        || domain.is_empty()
        || !domain.contains('.')
        || domain.starts_with('.')
        || domain.ends_with('.')
        || domain.contains("..")
    {
        return Err(AppError::BadRequest(
            "Niepoprawny format adresu email".to_string(),
        ));
    }

    Ok(normalized)
}

/// Waliduje długość hasła (`8..=128` znaków; bez `trim()`, ponieważ spacje mogą być częścią hasła).
pub fn validate_password(plain: &str) -> AppResult<()> {
    let len = plain.chars().count();
    if len < MIN_PASSWORD_LEN {
        return Err(AppError::BadRequest(format!(
            "Hasło musi mieć co najmniej {MIN_PASSWORD_LEN} znaków"
        )));
    }
    if len > MAX_PASSWORD_LEN {
        return Err(AppError::BadRequest(format!(
            "Hasło może mieć maksymalnie {MAX_PASSWORD_LEN} znaków"
        )));
    }
    Ok(())
}

/// Synchroniczne hashowanie Argon2id z losową 128-bitową solą (zwraca ciąg w formacie PHC).
pub fn hash_password_sync(plain: &str) -> Result<String, String> {
    let salt = SaltString::generate(&mut OsRng);
    Argon2::default()
        .hash_password(plain.as_bytes(), &salt)
        .map(|hash| hash.to_string())
        .map_err(|err| err.to_string())
}

/// Synchroniczna weryfikacja hasła względem hasha PHC Argon2id.
pub fn verify_password_sync(plain: &str, hash: &str) -> bool {
    let Ok(parsed) = PasswordHash::new(hash) else {
        return false;
    };
    Argon2::default()
        .verify_password(plain.as_bytes(), &parsed)
        .is_ok()
}

/// Hashuje hasło w puli wątków blokujących (`spawn_blocking`), aby nie blokować runtime'u Tokio.
pub async fn hash_password(plain: String) -> AppResult<String> {
    tokio::task::spawn_blocking(move || hash_password_sync(&plain))
        .await
        .map_err(|err| AppError::Internal(format!("Błąd zadania hashowania hasła: {err}")))?
        .map_err(|err| AppError::Internal(format!("Błąd algorytmu Argon2id: {err}")))
}

/// Weryfikuje hasło względem zapisanego hasha PHC w puli wątków blokujących (`spawn_blocking`).
pub async fn verify_password(plain: String, hash: String) -> AppResult<bool> {
    tokio::task::spawn_blocking(move || verify_password_sync(&plain, &hash))
        .await
        .map_err(|err| AppError::Internal(format!("Błąd zadania weryfikacji hasła: {err}")))
}

/// Leniwie generowany poprawny hash Argon2id używany do wyrównania czasu odpowiedzi,
/// gdy użytkownik o podanym loginie/emailu nie istnieje (ochrona przed enumeracją kont).
fn dummy_password_hash() -> &'static str {
    static DUMMY_HASH: OnceLock<String> = OnceLock::new();
    DUMMY_HASH.get_or_init(|| {
        hash_password_sync("bankrut-dummy-password-for-timing-mitigation")
            .expect("wygenerowanie dummy hasha Argon2id nie może się nie udać")
    })
}

/// Uruchamia weryfikację Argon2id na dummy-hashu, aby czas odpowiedzi dla nieistniejącego
/// konta był zbliżony do czasu odpowiedzi przy błędnym haśle.
pub async fn verify_dummy_password(plain: String) {
    let _ = tokio::task::spawn_blocking(move || {
        let _ = verify_password_sync(&plain, dummy_password_hash());
    })
    .await;
}
