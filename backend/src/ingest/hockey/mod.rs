// src/ingest/hockey/mod.rs
//! Hokej na lodzie — NHL bez klucza API (`https://api-web.nhle.com/v1/schedule/{YYYY-MM-DD}`).
//!
//! Synchronizuje sezony regularne i fazę Playoffs iterując po tygodniach (`nextStartDate`),
//! co zapewnia brak duplikatów oraz automatyczną obsługę sezonów historycznych (w tym sezonów
//! pandemicznych 2019-2020 i 2020-2021).

pub mod nhl_api;
pub mod teams;

use std::collections::{BTreeMap, HashSet};

use chrono::{NaiveDate, Utc};

pub use nhl_api::{
    build_nhl_schedule_url, build_nhl_season_code, format_nhl_season, map_nhl_status,
    normalize_nhl_outcome_type, parse_nhl_schedule_page, resolve_nhl_season_type, NhlSchedulePage,
    NHL_API_BASE_URL, NHL_GAME_TYPE_PLAYOFFS, NHL_GAME_TYPE_REGULAR, NHL_REQUEST_DELAY,
    NHL_REQUEST_TIMEOUT, NHL_RETRY_DELAYS,
};
pub use teams::{
    find_nhl_team_name_by_code, normalize_nhl_team_code, normalize_nhl_team_name,
    resolve_nhl_team_name,
};

use super::{fetch_text_with_timeout, season_start_year, store_matches, IngestedMatch};
use crate::{
    config::resolve_history_years,
    error::{AppError, AppResult},
    state::AppState,
};

/// Miesiąc i dzień startu skanowania sezonu NHL (łapie wczesne mecze Global Series w Europie).
const NHL_SEASON_START_MONTH: u32 = 9;
const NHL_SEASON_START_DAY: u32 = 25;

/// Górna granica skanowania pojedynczego sezonu (obejmuje także finały bańki 2019-2020 we wrześniu).
const NHL_SEASON_END_MONTH: u32 = 10;
const NHL_SEASON_END_DAY: u32 = 1;

/// Twardy limit stron tygodniowych na jeden sezon (chroni przed nieskończoną pętlą przy błędnym `nextStartDate`).
const NHL_MAX_WEEKS_PER_SEASON: usize = 60;

/// Wyznacza datę początkową i górną granicę skanowania dla wskazanego roku startowego sezonu NHL.
pub fn resolve_nhl_season_date_bounds(start_year: i32) -> AppResult<(NaiveDate, NaiveDate)> {
    let start_date =
        NaiveDate::from_ymd_opt(start_year, NHL_SEASON_START_MONTH, NHL_SEASON_START_DAY)
            .ok_or_else(|| {
                AppError::Internal(format!(
                    "Niepoprawna data startowa sezonu NHL dla roku {start_year}"
                ))
            })?;
    let end_date =
        NaiveDate::from_ymd_opt(start_year + 1, NHL_SEASON_END_MONTH, NHL_SEASON_END_DAY)
            .ok_or_else(|| {
                AppError::Internal(format!(
                    "Niepoprawna data końcowa sezonu NHL dla roku {start_year}"
                ))
            })?;
    Ok((start_date, end_date))
}

/// Pobiera i zapisuje w bazie pełny sezon NHL (`Regular Season` + `Playoffs`) dla roku `start_year`.
pub async fn sync_nhl_season(state: &AppState, start_year: i32) -> AppResult<usize> {
    let expected_season_code = build_nhl_season_code(start_year);
    let (mut cursor_date, end_date) = resolve_nhl_season_date_bounds(start_year)?;

    let mut visited_dates: HashSet<NaiveDate> = HashSet::new();
    let mut matches_by_game_id: BTreeMap<i64, IngestedMatch> = BTreeMap::new();
    let mut has_sent_request = false;

    while cursor_date < end_date
        && visited_dates.len() < NHL_MAX_WEEKS_PER_SEASON
        && visited_dates.insert(cursor_date)
    {
        if has_sent_request {
            tokio::time::sleep(NHL_REQUEST_DELAY).await;
        }
        has_sent_request = true;

        let url = build_nhl_schedule_url(cursor_date);
        let body = fetch_text_with_timeout(
            &state.http_client,
            &url,
            &[],
            NHL_REQUEST_TIMEOUT,
            &NHL_RETRY_DELAYS,
        )
        .await?;

        let page = parse_nhl_schedule_page(&body, Some(expected_season_code))?;
        for ingested_match in page.matches {
            if let Some(game_id) = ingested_match.external_ids["nhl_game_id"].as_i64() {
                matches_by_game_id.insert(game_id, ingested_match);
            }
        }

        // Gdy na stronie pojawiają się wyłącznie mecze kolejnego sezonu, dany sezon jest już zamknięty.
        if page.has_newer_season && !page.has_expected_season {
            break;
        }

        match page.next_start_date {
            Some(next_date) if next_date > cursor_date => cursor_date = next_date,
            _ => break,
        }
    }

    let mut season_matches: Vec<IngestedMatch> = matches_by_game_id.into_values().collect();
    season_matches.sort_by(|left, right| {
        left.match_date.cmp(&right.match_date).then_with(|| {
            left.external_ids["nhl_game_id"]
                .as_i64()
                .cmp(&right.external_ids["nhl_game_id"].as_i64())
        })
    });

    store_matches(&state.db, &season_matches).await
}

/// Synchronizuje mecze NHL: przy `include_history = true` pobiera zakres od `INGEST_NHL_START_SEASON`
/// (domyślnie 2 ostatnie zakończone sezony) oraz bieżący sezon; błąd pojedynczego sezonu nie przerywa reszty.
pub async fn sync(state: &AppState, include_history: bool) -> AppResult<usize> {
    let current_season = season_start_year(Utc::now());
    let history_seasons = if include_history {
        resolve_history_years(state.config.ingest_nhl_start_season, current_season)
    } else {
        Vec::new()
    };

    let mut total_saved = 0;
    for season_year in history_seasons
        .into_iter()
        .chain(std::iter::once(current_season))
    {
        match sync_nhl_season(state, season_year).await {
            Ok(count) => {
                tracing::info!(season = season_year, count, "NHL API: zapisano mecze");
                total_saved += count;
            }
            Err(err) => {
                tracing::warn!(season = season_year, "NHL API: pominięto sezon: {err}");
            }
        }
    }

    Ok(total_saved)
}
