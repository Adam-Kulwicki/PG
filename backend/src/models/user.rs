// src/models/user.rs
//! Modele kont ludzkich typerów, ich profili, kuponów i rankingu (`users`, `user_bets`).

use std::fmt;

use chrono::{DateTime, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use sqlx::FromRow;
use utoipa::ToSchema;

/// Wewnętrzny rekord tabeli `users` – nie implementuje `Serialize` ani `ToSchema`,
/// aby `password_hash` i `token_version` nigdy nie mogły wyciec w odpowiedzi API.
#[derive(Clone, FromRow)]
pub struct User {
    pub id: i32,
    pub username: String,
    pub email: String,
    pub password_hash: String,
    pub role: String,
    pub token_version: i32,
    pub initial_bankroll: Decimal,
    pub current_bankroll: Decimal,
    pub is_active: bool,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
    pub last_login_at: Option<DateTime<Utc>>,
}

impl fmt::Debug for User {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("User")
            .field("id", &self.id)
            .field("username", &self.username)
            .field("email", &self.email)
            .field("password_hash", &"[REDACTED]")
            .field("role", &self.role)
            .field("token_version", &self.token_version)
            .field("initial_bankroll", &self.initial_bankroll)
            .field("current_bankroll", &self.current_bankroll)
            .field("is_active", &self.is_active)
            .field("created_at", &self.created_at)
            .field("updated_at", &self.updated_at)
            .field("last_login_at", &self.last_login_at)
            .finish()
    }
}

/// Prywatny profil zalogowanego użytkownika (zwracany przez `/api/v1/auth/*`).
#[derive(Debug, Clone, Serialize, Deserialize, ToSchema)]
pub struct UserProfileDto {
    #[schema(example = 1)]
    pub id: i32,
    #[schema(example = "jan_typer")]
    pub username: String,
    #[schema(example = "jan@example.com")]
    pub email: String,
    /// Rola użytkownika: `"USER"` lub `"ADMIN"`.
    #[schema(example = "USER")]
    pub role: String,
    /// Kapitał początkowy nadany przy rejestracji.
    #[schema(example = 1000.00)]
    pub initial_bankroll: Decimal,
    /// Aktualne saldo portfela typera.
    #[schema(example = 1050.00)]
    pub current_bankroll: Decimal,
    #[schema(example = true)]
    pub is_active: bool,
    pub created_at: DateTime<Utc>,
    pub last_login_at: Option<DateTime<Utc>>,
}

impl From<User> for UserProfileDto {
    fn from(user: User) -> Self {
        Self {
            id: user.id,
            username: user.username,
            email: user.email,
            role: user.role,
            initial_bankroll: user.initial_bankroll,
            current_bankroll: user.current_bankroll,
            is_active: user.is_active,
            created_at: user.created_at,
            last_login_at: user.last_login_at,
        }
    }
}

/// Pojedynczy kupon postawiony przez ludzkiego użytkownika przez REST API (`user_bets`).
#[derive(Debug, Clone, Serialize, Deserialize, FromRow, ToSchema)]
pub struct UserBet {
    #[schema(example = 1)]
    pub id: i32,
    #[schema(example = 1)]
    pub user_id: i32,
    #[schema(example = 4)]
    pub match_id: i32,
    /// Obstawiany wynik: `"HOME"`, `"DRAW"` lub `"AWAY"`.
    #[schema(example = "HOME")]
    pub bet_selection: String,
    /// Postawiona kwota (odjęta z portfela w chwili przyjęcia zakładu).
    #[schema(example = 50.00)]
    pub stake: Decimal,
    /// Kurs zamrożony w momencie zawarcia zakładu.
    #[schema(example = 2.15)]
    pub odds_taken: Decimal,
    /// Wartość oczekiwana (`EV = prob * odds - 1`) wg średniej predykcji modeli w chwili zakładu.
    #[schema(example = 0.0425)]
    pub expected_value: Option<Decimal>,
    /// Stan kuponu: `"PENDING"`, `"WON"`, `"LOST"` lub `"VOID"`.
    #[schema(example = "PENDING")]
    pub status: String,
    /// Wynik netto: `0` dla `PENDING`/`VOID`, `-stake` dla `LOST`, `stake * (kurs - 1)` dla `WON`.
    #[schema(example = 0.00)]
    pub profit_loss: Decimal,
    /// Opcjonalna notatka gracza do kuponu.
    #[schema(example = "Gospodarze wygrali 5 ostatnich meczów u siebie")]
    pub note: Option<String>,
    pub placed_at: DateTime<Utc>,
    pub settled_at: Option<DateTime<Utc>>,
}

/// Wiersz publicznego rankingu typerów (nie ujawnia adresu `email` ani danych uwierzytelniających).
#[derive(Debug, Clone, Serialize, FromRow, ToSchema)]
pub struct UserLeaderboardEntryDto {
    #[schema(example = 1)]
    pub id: i32,
    #[schema(example = "jan_typer")]
    pub username: String,
    #[schema(example = 1000.00)]
    pub initial_bankroll: Decimal,
    #[schema(example = 1142.50)]
    pub current_bankroll: Decimal,
    /// Zysk lub strata netto (`current_bankroll - initial_bankroll`).
    #[schema(example = 142.50)]
    pub total_profit: Decimal,
    /// Zwrot z kapitału w procentach (`round(total_profit / initial_bankroll * 100, 2)`).
    #[schema(example = 14.25)]
    pub roi_pct: Decimal,
    /// Łączna liczba postawionych kuponów (wszystkie statusy).
    #[schema(example = 18)]
    pub total_bets: i64,
    /// Liczba wygranych kuponów (`status = 'WON'`).
    #[schema(example = 11)]
    pub won_bets: i64,
}
