// src/ingest/basketball/mod.rs
//! Koszykówka (bez kluczy API dla NBA):
//! - **`stats.nba.com`** (`teamgamelogs` Base + Advanced oraz `leaguedashplayerstats` Advanced PerGame),
//! - **`cdn.nba.com`** (`scheduleLeagueV2.json` dla pełnego terminarza i `todaysScoreboard_00.json` dla kwart/LIVE),
//! - **ESPN public API** (`site.api.espn.com` — bieżący raport kontuzji i zawieszeń NBA),
//! - opcjonalnie **Euroliga** z TheSportsDB (`THESPORTSDB_EUROLEAGUE_ID`).

pub mod espn_injuries;
pub mod nba_cdn;
pub mod nba_stats;

use chrono::{NaiveDate, NaiveDateTime, NaiveTime, Utc};
use serde_json::{json, Value};

use super::{
    fetch_text, full_season_label, season_start_year, store_matches, winner_from_scores,
    IngestedMatch, IngestedParticipant,
};
use crate::{
    config::resolve_history_years,
    error::{AppError, AppResult},
    models::match_model::MatchDetails,
    state::AppState,
};

pub use espn_injuries::{
    normalize_espn_injury_status, parse_espn_nba_injuries, store_nba_injuries, sync_nba_injuries,
    IngestedNbaInjury, ESPN_NBA_INJURIES_URL,
};
pub use nba_cdn::{
    nba_season_type_from_game_id, parse_nba_schedule, parse_nba_scoreboard, sync_nba_schedule,
    sync_nba_scoreboard, NBA_CDN_SCHEDULE_URL, NBA_CDN_SCOREBOARD_URL,
};
pub use nba_stats::{
    nba_player_stats_url, nba_team_gamelogs_url, parse_nba_player_stats, parse_nba_team_gamelogs,
    store_nba_player_stats, sync_nba_player_stats_season, sync_nba_stats_season,
    IngestedNbaPlayerStats, NBA_STATS_HEADERS,
};

/// Ujednolica nazwy drużyn NBA między `stats.nba.com`, `cdn.nba.com` i ESPN (w tym historyczne).
pub fn normalize_nba_team_name(name: &str) -> &str {
    match name.trim() {
        "LA Clippers" => "Los Angeles Clippers",
        "Charlotte Bobcats" => "Charlotte Hornets",
        "New Orleans Hornets" => "New Orleans Pelicans",
        "New Jersey Nets" => "Brooklyn Nets",
        other => other,
    }
}

/// Normalizuje skróty drużyn NBA (w tym 6 niestandardowych kodów ESPN: `GS`, `NO`, `NY`, `SA`, `UTAH`, `WSH`)
/// do oficjalnych 3-literowych kodów `stats.nba.com`.
pub fn normalize_nba_team_code(code: &str) -> String {
    match code.trim().to_ascii_uppercase().as_str() {
        "GS" => "GSW".to_string(),
        "NO" | "NOH" | "NOK" => "NOP".to_string(),
        "NY" => "NYK".to_string(),
        "SA" => "SAS".to_string(),
        "UTAH" | "UT" => "UTA".to_string(),
        "WSH" => "WAS".to_string(),
        "BRK" | "NJN" => "BKN".to_string(),
        "PHO" => "PHX".to_string(),
        "CHO" | "CHH" => "CHA".to_string(),
        other => other.to_string(),
    }
}

/// Zwraca oficjalny 3-literowy kod NBA na podstawie pełnej (lub znormalizowanej) nazwy drużyny.
pub fn nba_team_code_from_name(name: &str) -> Option<&'static str> {
    match normalize_nba_team_name(name) {
        "Atlanta Hawks" => Some("ATL"),
        "Boston Celtics" => Some("BOS"),
        "Brooklyn Nets" => Some("BKN"),
        "Charlotte Hornets" => Some("CHA"),
        "Chicago Bulls" => Some("CHI"),
        "Cleveland Cavaliers" => Some("CLE"),
        "Dallas Mavericks" => Some("DAL"),
        "Denver Nuggets" => Some("DEN"),
        "Detroit Pistons" => Some("DET"),
        "Golden State Warriors" => Some("GSW"),
        "Houston Rockets" => Some("HOU"),
        "Indiana Pacers" => Some("IND"),
        "Los Angeles Clippers" => Some("LAC"),
        "Los Angeles Lakers" => Some("LAL"),
        "Memphis Grizzlies" => Some("MEM"),
        "Miami Heat" => Some("MIA"),
        "Milwaukee Bucks" => Some("MIL"),
        "Minnesota Timberwolves" => Some("MIN"),
        "New Orleans Pelicans" => Some("NOP"),
        "New York Knicks" => Some("NYK"),
        "Oklahoma City Thunder" => Some("OKC"),
        "Orlando Magic" => Some("ORL"),
        "Philadelphia 76ers" => Some("PHI"),
        "Phoenix Suns" => Some("PHX"),
        "Portland Trail Blazers" => Some("POR"),
        "Sacramento Kings" => Some("SAC"),
        "San Antonio Spurs" => Some("SAS"),
        "Toronto Raptors" => Some("TOR"),
        "Utah Jazz" => Some("UTA"),
        "Washington Wizards" => Some("WAS"),
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// TheSportsDB (Euroliga)
// ---------------------------------------------------------------------------

/// Zamienia wartość JSON (liczbę lub napis, bo API bywa niespójne) na `i32`.
fn json_to_i32(value: &Value) -> Option<i32> {
    value
        .as_i64()
        .map(|n| n as i32)
        .or_else(|| value.as_str().and_then(|s| s.trim().parse().ok()))
}

/// Parsuje odpowiedź `eventsseason.php`. Pole `events` bywa `null`, gdy sezon nie ma meczów.
pub fn parse_thesportsdb_events(json: &str, season: &str) -> AppResult<Vec<IngestedMatch>> {
    let root: Value = serde_json::from_str(json)
        .map_err(|e| AppError::ExternalData(format!("TheSportsDB: {}", e)))?;

    let mut result = Vec::new();
    for event in root["events"].as_array().into_iter().flatten() {
        let (Some(home), Some(away)) =
            (event["strHomeTeam"].as_str(), event["strAwayTeam"].as_str())
        else {
            continue;
        };

        // Preferujemy pełny znacznik czasu (UTC), a w razie jego braku składamy datę i godzinę.
        let match_date = event["strTimestamp"]
            .as_str()
            .and_then(|t| NaiveDateTime::parse_from_str(t, "%Y-%m-%dT%H:%M:%S").ok())
            .map(|t| t.and_utc())
            .or_else(|| {
                let date = event["dateEvent"]
                    .as_str()
                    .and_then(|d| NaiveDate::parse_from_str(d, "%Y-%m-%d").ok())?;
                let time = event["strTime"]
                    .as_str()
                    .and_then(|t| NaiveTime::parse_from_str(t, "%H:%M:%S").ok())
                    .unwrap_or(NaiveTime::MIN);
                Some(date.and_time(time).and_utc())
            });
        let Some(match_date) = match_date else {
            continue;
        };

        let game_date = event["dateEvent"]
            .as_str()
            .and_then(|d| d.get(..10))
            .map(str::to_string)
            .or_else(|| Some(match_date.format("%Y-%m-%d").to_string()));

        let scores = json_to_i32(&event["intHomeScore"]).zip(json_to_i32(&event["intAwayScore"]));
        let postponed = event["strPostponed"]
            .as_str()
            .is_some_and(|p| p.eq_ignore_ascii_case("yes"));
        let status = if postponed {
            "POSTPONED"
        } else if scores.is_some() {
            "FINISHED"
        } else {
            "SCHEDULED"
        };
        let scores = if status == "FINISHED" { scores } else { None };

        result.push(IngestedMatch {
            sport: "BASKETBALL",
            competition_code: "EUROLEAGUE".to_string(),
            competition_name: "Euroleague".to_string(),
            competition_country: Some("Europe".to_string()),
            season: season.to_string(),
            match_date,
            status: status.to_string(),
            home: IngestedParticipant::new(home, None),
            away: IngestedParticipant::new(away, None),
            home_score: scores.map(|(h, _)| h),
            away_score: scores.map(|(_, a)| a),
            winner: scores
                .and_then(|(h, a)| winner_from_scores(h, a, false))
                .map(str::to_string),
            details: MatchDetails::Basketball {
                quarters: vec![],
                overtime: false,
                game_date,
                is_neutral_site: None,
                season_type: None,
                home_stats: None,
                away_stats: None,
            },
            external_ids: json!({ "thesportsdb": event["idEvent"] }),
        });
    }
    Ok(result)
}

// ---------------------------------------------------------------------------
// Synchronizacja
// ---------------------------------------------------------------------------

/// Importuje koszykówkę bez użycia kluczy API dla NBA:
/// 1) `stats.nba.com/stats/teamgamelogs` (Base + Advanced) dla historii i bieżącego sezonu,
/// 2) `cdn.nba.com/static/json/staticData/scheduleLeagueV2.json` (terminarz, dokładne UTC, `isNeutral`),
/// 3) `cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json` (statusy LIVE i kwarty),
/// 4) `stats.nba.com/stats/leaguedashplayerstats` (statystyki zaawansowane graczy PerGame),
/// 5) `site.api.espn.com/.../nba/injuries` (bieżący raport kontuzji i zawieszeń),
/// 6) opcjonalnie Euroliga z TheSportsDB (`THESPORTSDB_EUROLEAGUE_ID`).
pub async fn sync(state: &AppState, include_history: bool) -> AppResult<usize> {
    let current = season_start_year(Utc::now());
    let history_seasons = if include_history {
        resolve_history_years(state.config.ingest_nba_start_season, current)
    } else {
        Vec::new()
    };

    let mut total = 0;

    // 1. Statystyki drużynowe NBA (Base + Advanced) dla sezonów historycznych i bieżącego.
    for season in history_seasons
        .iter()
        .copied()
        .chain(std::iter::once(current))
    {
        match sync_nba_stats_season(state, season).await {
            Ok(count) => total += count,
            Err(err) => tracing::warn!(season, "NBA Stats (teamgamelogs): pominięto sezon: {err}"),
        }
    }

    // 2. Pełny terminarz bieżącego sezonu z NBA CDN (dokładne godziny UTC, SCHEDULED/LIVE/FINISHED, isNeutral).
    match sync_nba_schedule(state).await {
        Ok(count) => {
            tracing::info!(count, "NBA CDN (scheduleLeagueV2): zapisano mecze");
            total += count;
        }
        Err(err) => tracing::warn!("NBA CDN (scheduleLeagueV2): pominięto terminarz: {err}"),
    }

    // 3. Dzisiejszy scoreboard z NBA CDN (aktualne mecze LIVE oraz punkty w kwartach/dogrywkach).
    match sync_nba_scoreboard(state).await {
        Ok(count) => {
            tracing::info!(count, "NBA CDN (todaysScoreboard): zaktualizowano mecze");
            total += count;
        }
        Err(err) => tracing::warn!("NBA CDN (todaysScoreboard): pominięto scoreboard: {err}"),
    }

    // 4. Statystyki zaawansowane zawodników (leaguedashplayerstats Advanced PerGame).
    for season in history_seasons
        .iter()
        .copied()
        .chain(std::iter::once(current))
    {
        match sync_nba_player_stats_season(state, season).await {
            Ok(count) => tracing::info!(
                season,
                count,
                "NBA Stats (leaguedashplayerstats): zapisano statystyki zawodników"
            ),
            Err(err) => tracing::warn!(
                season,
                "NBA Stats (leaguedashplayerstats): pominięto sezon: {err}"
            ),
        }
    }

    // 5. Bieżący raport kontuzji i zawieszeń NBA z publicznego API ESPN.
    if state.config.ingest_nba_injuries_enabled {
        match sync_nba_injuries(state).await {
            Ok(count) => tracing::info!(count, "ESPN NBA Injuries: zapisano raport kontuzji"),
            Err(err) => tracing::warn!("ESPN NBA Injuries: pominięto raport kontuzji: {err}"),
        }
    }

    // 6. Opcjonalna Euroliga z TheSportsDB.
    if let Some(league_id) = &state.config.thesportsdb_euroleague_id {
        let mut euroleague_seasons = history_seasons;
        euroleague_seasons.push(current);

        for season in euroleague_seasons {
            let label = full_season_label(season);
            let url = format!(
                "https://www.thesportsdb.com/api/v1/json/123/eventsseason.php?id={}&s={}",
                league_id, label
            );
            let result = async {
                let body = fetch_text(&state.http_client, &url, &[]).await?;
                let matches = parse_thesportsdb_events(&body, &label)?;
                store_matches(&state.db, &matches).await
            }
            .await;

            match result {
                Ok(count) => {
                    tracing::info!(season = %label, count, "TheSportsDB: zapisano mecze");
                    total += count;
                }
                Err(err) => {
                    tracing::warn!(season = %label, "TheSportsDB: pominięto sezon: {}", err);
                }
            }
        }
    }

    Ok(total)
}
