// tests/auth.rs
use backend::auth::{
    decode_token, encode_token,
    extractor::extract_bearer_token,
    hash_password,
    jwt::{Claims, UserRole},
    validate_email, validate_password, validate_username, verify_dummy_password, verify_password,
};
use chrono::Utc;
use jsonwebtoken::{Algorithm, EncodingKey, Header};

const TEST_SECRET: &str = "test-secret-key-at-least-32-characters-long!";

#[tokio::test]
async fn argon2_hashes_use_unique_salts_and_verify_correctly() {
    let hash1 = hash_password("SilneHaslo123!".to_string())
        .await
        .expect("hashowanie hasła musi się powieść");
    let hash2 = hash_password("SilneHaslo123!".to_string())
        .await
        .expect("drugie hashowanie tego samego hasła musi się powieść");

    assert!(
        hash1.starts_with("$argon2id$"),
        "oczekiwano formatu PHC Argon2id, otrzymano: {hash1}"
    );
    assert_ne!(
        hash1, hash2,
        "każde hashowanie musi generować osobną losową sól"
    );

    assert!(verify_password("SilneHaslo123!".to_string(), hash1.clone())
        .await
        .unwrap());
    assert!(verify_password("SilneHaslo123!".to_string(), hash2)
        .await
        .unwrap());
    assert!(!verify_password("ZleHaslo123!".to_string(), hash1)
        .await
        .unwrap());
    assert!(
        !verify_password("SilneHaslo123!".to_string(), "niepoprawny_hash".to_string())
            .await
            .unwrap()
    );
}

#[tokio::test]
async fn dummy_password_verification_completes_cleanly() {
    verify_dummy_password("dowolne-haslo".to_string()).await;
}

#[test]
fn validates_username_rules() {
    assert_eq!(validate_username("jan_typer").unwrap(), "jan_typer");
    assert_eq!(validate_username("  Adam-123  ").unwrap(), "Adam-123");
    assert_eq!(validate_username("abc").unwrap(), "abc");
    assert_eq!(validate_username(&"a".repeat(40)).unwrap(), "a".repeat(40));

    assert!(validate_username("").is_err());
    assert!(validate_username("ab").is_err());
    assert!(validate_username(&"a".repeat(41)).is_err());
    assert!(validate_username("jan@example.com").is_err());
    assert!(validate_username("jan kowalski").is_err());
    assert!(validate_username("żółć").is_err());
}

#[test]
fn validates_and_normalizes_email() {
    assert_eq!(
        validate_email("  Jan.Kowalski+bet@Example.COM  ").unwrap(),
        "jan.kowalski+bet@example.com"
    );

    for invalid in [
        "",
        "brak-malpy.pl",
        "a@b@c.pl",
        "@example.com",
        "user@",
        "user@localhost",
        "user@.example.com",
        "user@example.com.",
        "user@ex..ample.com",
        "user name@example.com",
    ] {
        assert!(
            validate_email(invalid).is_err(),
            "oczekiwano odrzucenia emaila: {invalid}"
        );
    }
}

#[test]
fn validates_password_length_without_trimming() {
    assert!(validate_password("12345678").is_ok());
    assert!(validate_password("   12   ").is_ok());
    assert!(validate_password(&"p".repeat(128)).is_ok());

    assert!(validate_password("1234567").is_err());
    assert!(validate_password(&"p".repeat(129)).is_err());
}

#[test]
fn jwt_roundtrip_generates_unique_jti_and_rejects_invalid_tokens() {
    let (token1, expires_in) = encode_token(TEST_SECRET, 24, 42, "jan_typer", "ADMIN", 3)
        .expect("generowanie JWT musi się powieść");
    let (token2, _) = encode_token(TEST_SECRET, 24, 42, "jan_typer", "ADMIN", 3)
        .expect("generowanie drugiego JWT musi się powieść");

    assert_eq!(expires_in, 24 * 3600);

    let claims1 = decode_token(TEST_SECRET, &token1).expect("poprawny token musi się zweryfikować");
    let claims2 = decode_token(TEST_SECRET, &token2).expect("drugi token musi się zweryfikować");

    assert_eq!(claims1.user_id().unwrap(), 42);
    assert_eq!(claims1.username, "jan_typer");
    assert_eq!(claims1.role, "ADMIN");
    assert_eq!(claims1.token_version, 3);
    assert_eq!(claims1.jti.len(), 32);
    assert!(claims1.exp > claims1.iat);
    assert_ne!(
        claims1.jti, claims2.jti,
        "każdy wygenerowany token musi mieć unikalny jti"
    );

    // Zły sekret
    assert!(decode_token("zly-sekret-o-innej-wartosci-1234567890", &token1).is_err());

    // Zmodyfikowany payload
    let mut parts: Vec<&str> = token1.split('.').collect();
    assert_eq!(parts.len(), 3);
    let flipped = if parts[1].starts_with('a') { "b" } else { "a" };
    let tampered_payload = format!("{flipped}{}", &parts[1][1..]);
    parts[1] = &tampered_payload;
    let tampered = parts.join(".");
    assert!(decode_token(TEST_SECRET, &tampered).is_err());

    // Wygasły token
    let now = Utc::now().timestamp() as usize;
    let expired_claims = Claims {
        sub: "42".to_string(),
        jti: "0123456789abcdef0123456789abcdef".to_string(),
        username: "jan_typer".to_string(),
        role: "USER".to_string(),
        token_version: 0,
        iat: now.saturating_sub(7200),
        exp: now.saturating_sub(60),
    };
    let expired_token = jsonwebtoken::encode(
        &Header::new(Algorithm::HS256),
        &expired_claims,
        &EncodingKey::from_secret(TEST_SECRET.as_bytes()),
    )
    .unwrap();
    assert!(decode_token(TEST_SECRET, &expired_token).is_err());

    // Token podpisany innym algorytmem (HS512 zamiast HS256)
    let hs512_claims = Claims {
        sub: "42".to_string(),
        jti: "fedcba9876543210fedcba9876543210".to_string(),
        username: "jan_typer".to_string(),
        role: "USER".to_string(),
        token_version: 0,
        iat: now,
        exp: now + 3600,
    };
    let hs512_token = jsonwebtoken::encode(
        &Header::new(Algorithm::HS512),
        &hs512_claims,
        &EncodingKey::from_secret(TEST_SECRET.as_bytes()),
    )
    .unwrap();
    assert!(decode_token(TEST_SECRET, &hs512_token).is_err());
}

#[test]
fn extracts_bearer_token_and_parses_roles() {
    assert_eq!(
        extract_bearer_token("Bearer abc.def.ghi"),
        Some("abc.def.ghi")
    );
    assert_eq!(
        extract_bearer_token("bearer   abc.def.ghi  "),
        Some("abc.def.ghi")
    );
    assert_eq!(extract_bearer_token("Basic dXNlcjpwYXNz"), None);
    assert_eq!(extract_bearer_token("Bearer   "), None);
    assert_eq!(extract_bearer_token("abc.def.ghi"), None);

    assert_eq!(UserRole::parse("user"), Some(UserRole::User));
    assert_eq!(UserRole::parse("ADMIN"), Some(UserRole::Admin));
    assert_eq!(UserRole::parse("superadmin"), None);
}
