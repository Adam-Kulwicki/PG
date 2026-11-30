// src/auth/mod.rs
//! Moduł uwierzytelniania użytkowników: hashowanie Argon2id, tokeny JWT HS256 i extractory Axum.

pub mod extractor;
pub mod jwt;
pub mod password;

pub use extractor::{AdminUser, AuthUser};
pub use jwt::{decode_token, encode_token, Claims, UserRole};
pub use password::{
    hash_password, validate_email, validate_password, validate_username, verify_dummy_password,
    verify_password,
};
