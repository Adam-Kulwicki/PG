// src/api/mod.rs
//! Warstwa REST API (`/api/v1/...`) – składa routery poszczególnych zasobów.
pub mod agents;
pub mod auth;
pub mod basketball;
pub mod docs;
pub mod health;
pub mod ingest;
pub mod matches;
pub mod predictions;
pub mod simulation;
pub mod users;

use crate::state::AppState;
use axum::Router;

/// Główny router REST; każdy zasób jest zagnieżdżony pod własnym prefiksem.
pub fn router() -> Router<AppState> {
    Router::new()
        .nest("/auth", auth::router())
        .nest("/users", users::router())
        .nest("/matches", matches::router())
        .nest("/basketball", basketball::router())
        .nest("/agents", agents::router())
        .nest("/ingest", ingest::router())
        .nest("/predictions", predictions::router())
        .nest("/simulation", simulation::router())
}
