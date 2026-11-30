// src/ingest/basketball/nba_cdn.rs
//! Publiczny, bezkluczowy NBA CDN (`cdn.nba.com`):
//! - `scheduleLeagueV2.json` — pełny terminarz bieżącego sezonu (`SCHEDULED`, `LIVE`, `FINISHED`, `POSTPONED`),
//!   dokładne godziny `gameDateTimeUTC`, kalendarzowa data USA `gameDateEst` i oficjalna flaga `isNeutral`.
//! - `todaysScoreboard_00.json` — bieżące statusy `LIVE` oraz punkty w kwartach i dogrywkach (`periods`).
//!
//! Oba endpointy używają dokładnie tego samego `gameId` co `stats.nba.com/stats/teamgamelogs`,
//! dzięki czemu `store_matches` scala rekordy deterministycznie po `external_ids.nba_game_id`.

use std::{collections::BTreeMap, time::Duration};

use chrono::{DateTime, NaiveDate, NaiveTime, Utc};
use serde::Deserialize;
use serde_json::json;

use super::{
    nba_stats::{NBA_STATS_HEADERS, NBA_STATS_RETRY_DELAYS},
    normalize_nba_team_code, normalize_nba_team_name,
};
use crate::{
    error::{AppError, AppResult},
    ingest::{
        fetch_text_with_timeout, full_season_label, normalize_season_label, season_start_year,
        store_matches, winner_from_scores, IngestedMatch, IngestedParticipant,
    },
    models::match_model::MatchDetails,
    state::AppState,
};

/// Pełny terminarz bieżącego sezonu NBA na publicznym CDN (wymaga `User-Agent` i `Referer`).
pub const NBA_CDN_SCHEDULE_URL: &str =
    "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json";

/// Dzisiejszy scoreboard NBA z punktami w kwartach/dogrywkach na publicznym CDN.
pub const NBA_CDN_SCOREBOARD_URL: &str =
    "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json";

/// Liczba regulaminowych kwart; `period > 4` lub więcej niż 4 okresy oznacza dogrywkę.
const REGULATION_PERIODS: i32 = 4;

/// Rozpoznaje typ rozgrywek NBA na podstawie prefiksu 10-znakowego `gameId`:
/// * `"002"` → `"Regular Season"`,
/// * `"004"` → `"Playoffs"`.
///
/// Mecze przedsezonowe (`001`), All-Star (`003`), Play-In (`005`) i finał NBA Cup (`006`) zwracają `None`
/// i są pomijane, aby zachować spójność 1:1 z `teamgamelogs` (`Regular Season` + `Playoffs`).
pub fn nba_season_type_from_game_id(game_id: &str) -> Option<&'static str> {
    if game_id.starts_with("002") {
        Some("Regular Season")
    } else if game_id.starts_with("004") {
        Some("Playoffs")
    } else {
        None
    }
}

/// Wyznacza pełną etykietę sezonu (`YYYY-YYYY`) z 10-znakowego `gameId` (np. `"0022600305"` → `"2026-2027"`).
fn season_from_nba_game_id(game_id: &str) -> Option<String> {
    let yy: i32 = game_id.get(3..5)?.parse().ok()?;
    let start_year = if yy >= 90 { 1900 + yy } else { 2000 + yy };
    Some(full_season_label(start_year))
}

/// Mapuje status meczu z NBA CDN (`gameStatus`: `1`=Scheduled, `2`=Live, `3`=Final)
/// z uwzględnieniem `postponedStatus` oraz komunikatów `PPD`/`Postponed`/`Cancelled`.
fn map_nba_cdn_status(
    game_status: i32,
    status_text: &str,
    postponed_status: Option<&str>,
) -> &'static str {
    if postponed_status
        .map(str::trim)
        .is_some_and(|p| p.eq_ignore_ascii_case("Y") || p.eq_ignore_ascii_case("A"))
    {
        return "POSTPONED";
    }

    let lowered = status_text.to_ascii_lowercase();
    if lowered.contains("ppd") || lowered.contains("postponed") {
        return "POSTPONED";
    }
    if lowered.contains("cancel") {
        return "CANCELLED";
    }

    match game_status {
        3 => "FINISHED",
        2 => "LIVE",
        _ => "SCHEDULED",
    }
}

/// Składa znormalizowaną pełną nazwę i obiekt uczestnika z pól drużyny NBA CDN.
/// Zwraca `None` dla nieobsadzonych meczów TBD (`teamId == 0` lub brak `teamName`/`teamCity`).
fn build_nba_cdn_participant(
    team_id: i64,
    team_city: Option<&str>,
    team_name: Option<&str>,
    team_tricode: Option<&str>,
) -> Option<IngestedParticipant> {
    if team_id <= 0 {
        return None;
    }
    let city = team_city.map(str::trim).filter(|s| !s.is_empty())?;
    let name = team_name.map(str::trim).filter(|s| !s.is_empty())?;
    let combined = format!("{city} {name}");
    let normalized = normalize_nba_team_name(&combined).to_string();
    let short_code = team_tricode
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(normalize_nba_team_code);

    let mut participant = IngestedParticipant::new(normalized, short_code);
    participant.metadata = json!({ "nba_team_id": team_id });
    Some(participant)
}

/// Parsuje datę kalendarzową USA z `gameDateEst` (`"2026-11-30T00:00:00Z"`) lub z `gameDates[].gameDate` (`"11/30/2026 00:00:00"`).
fn extract_us_game_date(
    game_date_est: Option<&str>,
    group_game_date: Option<&str>,
) -> Option<String> {
    if let Some(raw) = game_date_est {
        if let Some(prefix) = raw.get(..10) {
            if NaiveDate::parse_from_str(prefix, "%Y-%m-%d").is_ok() {
                return Some(prefix.to_string());
            }
        }
    }
    if let Some(raw) = group_game_date {
        if let Some(date_part) = raw.split_whitespace().next() {
            if let Ok(parsed) = NaiveDate::parse_from_str(date_part, "%m/%d/%Y") {
                return Some(parsed.format("%Y-%m-%d").to_string());
            }
            if NaiveDate::parse_from_str(date_part, "%Y-%m-%d").is_ok() {
                return Some(date_part.to_string());
            }
        }
    }
    None
}

// ---------------------------------------------------------------------------
// scheduleLeagueV2.json
// ---------------------------------------------------------------------------

#[derive(Debug, Deserialize)]
struct ScheduleRoot {
    #[serde(rename = "leagueSchedule")]
    league_schedule: LeagueSchedule,
}

#[derive(Debug, Deserialize)]
struct LeagueSchedule {
    #[serde(rename = "seasonYear", default)]
    season_year: Option<String>,
    #[serde(rename = "gameDates", default)]
    game_dates: Vec<ScheduleGameDate>,
}

#[derive(Debug, Deserialize)]
struct ScheduleGameDate {
    #[serde(rename = "gameDate", default)]
    game_date: Option<String>,
    #[serde(default)]
    games: Vec<ScheduleGame>,
}

#[derive(Debug, Deserialize)]
struct ScheduleGame {
    #[serde(rename = "gameId")]
    game_id: String,
    #[serde(rename = "gameStatus", default)]
    game_status: i32,
    #[serde(rename = "gameStatusText", default)]
    game_status_text: String,
    #[serde(rename = "gameDateEst", default)]
    game_date_est: Option<String>,
    #[serde(rename = "gameDateTimeUTC", default)]
    game_date_time_utc: Option<String>,
    #[serde(rename = "postponedStatus", default)]
    postponed_status: Option<String>,
    #[serde(rename = "isNeutral", default)]
    is_neutral: Option<bool>,
    #[serde(rename = "homeTeam")]
    home_team: ScheduleTeam,
    #[serde(rename = "awayTeam")]
    away_team: ScheduleTeam,
}

#[derive(Debug, Deserialize)]
struct ScheduleTeam {
    #[serde(rename = "teamId", default)]
    team_id: i64,
    #[serde(rename = "teamCity", default)]
    team_city: Option<String>,
    #[serde(rename = "teamName", default)]
    team_name: Option<String>,
    #[serde(rename = "teamTricode", default)]
    team_tricode: Option<String>,
    #[serde(default)]
    score: Option<i32>,
}

/// Parsuje odpowiedź `https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json`.
///
/// Pomija mecze przedsezonowe/All-Star/Cup (`gameId` inne niż `002`/`004`) oraz nieobsadzone pary TBD (`teamId == 0`).
pub fn parse_nba_schedule(json: &str) -> AppResult<Vec<IngestedMatch>> {
    let root: ScheduleRoot = serde_json::from_str(json)
        .map_err(|e| AppError::ExternalData(format!("NBA CDN scheduleLeagueV2: {e}")))?;

    let default_season = root
        .league_schedule
        .season_year
        .as_deref()
        .map(normalize_season_label)
        .filter(|s| !s.is_empty());

    let mut result = Vec::new();
    for date_group in root.league_schedule.game_dates {
        for game in date_group.games {
            let Some(season_type) = nba_season_type_from_game_id(&game.game_id) else {
                continue;
            };
            let (Some(home), Some(away)) = (
                build_nba_cdn_participant(
                    game.home_team.team_id,
                    game.home_team.team_city.as_deref(),
                    game.home_team.team_name.as_deref(),
                    game.home_team.team_tricode.as_deref(),
                ),
                build_nba_cdn_participant(
                    game.away_team.team_id,
                    game.away_team.team_city.as_deref(),
                    game.away_team.team_name.as_deref(),
                    game.away_team.team_tricode.as_deref(),
                ),
            ) else {
                continue;
            };

            let us_game_date = extract_us_game_date(
                game.game_date_est.as_deref(),
                date_group.game_date.as_deref(),
            );
            let match_date = game
                .game_date_time_utc
                .as_deref()
                .and_then(|raw| DateTime::parse_from_rfc3339(raw).ok())
                .map(|dt| dt.with_timezone(&Utc))
                .or_else(|| {
                    us_game_date
                        .as_deref()
                        .and_then(|d| NaiveDate::parse_from_str(d, "%Y-%m-%d").ok())
                        .map(|d| d.and_time(NaiveTime::MIN).and_utc())
                });
            let Some(match_date) = match_date else {
                continue;
            };

            let status = map_nba_cdn_status(
                game.game_status,
                &game.game_status_text,
                game.postponed_status.as_deref(),
            );
            let finished = status == "FINISHED";
            let scores = if finished {
                game.home_team.score.zip(game.away_team.score)
            } else {
                None
            };
            let overtime = finished && game.game_status_text.to_ascii_uppercase().contains("OT");
            let season = default_season
                .clone()
                .or_else(|| season_from_nba_game_id(&game.game_id))
                .unwrap_or_else(|| full_season_label(season_start_year(match_date)));

            result.push(IngestedMatch {
                sport: "BASKETBALL",
                competition_code: "NBA".to_string(),
                competition_name: "NBA".to_string(),
                competition_country: Some("USA".to_string()),
                season,
                match_date,
                status: status.to_string(),
                home,
                away,
                home_score: scores.map(|(h, _)| h),
                away_score: scores.map(|(_, a)| a),
                winner: scores
                    .and_then(|(h, a)| winner_from_scores(h, a, false))
                    .map(str::to_string),
                details: MatchDetails::Basketball {
                    quarters: vec![],
                    overtime,
                    game_date: us_game_date,
                    is_neutral_site: game.is_neutral,
                    season_type: Some(season_type.to_string()),
                    home_stats: None,
                    away_stats: None,
                },
                external_ids: json!({ "nba_game_id": game.game_id }),
            });
        }
    }

    result.sort_by(|a, b| {
        a.match_date.cmp(&b.match_date).then_with(|| {
            a.external_ids["nba_game_id"]
                .as_str()
                .cmp(&b.external_ids["nba_game_id"].as_str())
        })
    });
    Ok(result)
}

// ---------------------------------------------------------------------------
// todaysScoreboard_00.json
// ---------------------------------------------------------------------------

#[derive(Debug, Deserialize)]
struct ScoreboardRoot {
    scoreboard: ScoreboardPayload,
}

#[derive(Debug, Deserialize)]
struct ScoreboardPayload {
    #[serde(rename = "gameDate", default)]
    game_date: Option<String>,
    #[serde(default)]
    games: Vec<ScoreboardGame>,
}

#[derive(Debug, Deserialize)]
struct ScoreboardGame {
    #[serde(rename = "gameId")]
    game_id: String,
    #[serde(rename = "gameStatus", default)]
    game_status: i32,
    #[serde(rename = "gameStatusText", default)]
    game_status_text: String,
    #[serde(default)]
    period: Option<i32>,
    #[serde(rename = "gameTimeUTC", default)]
    game_time_utc: Option<String>,
    #[serde(rename = "gameEt", default)]
    game_et: Option<String>,
    #[serde(rename = "isNeutral", default)]
    is_neutral: Option<bool>,
    #[serde(rename = "homeTeam")]
    home_team: ScoreboardTeam,
    #[serde(rename = "awayTeam")]
    away_team: ScoreboardTeam,
}

#[derive(Debug, Deserialize)]
struct ScoreboardTeam {
    #[serde(rename = "teamId", default)]
    team_id: i64,
    #[serde(rename = "teamCity", default)]
    team_city: Option<String>,
    #[serde(rename = "teamName", default)]
    team_name: Option<String>,
    #[serde(rename = "teamTricode", default)]
    team_tricode: Option<String>,
    #[serde(default)]
    score: Option<i32>,
    #[serde(default)]
    periods: Vec<ScoreboardPeriod>,
}

#[derive(Debug, Deserialize)]
struct ScoreboardPeriod {
    period: i32,
    score: i32,
}

/// Składa listę `(home_pts, away_pts)` dla kolejnych kwart i dogrywek posortowanych po numerze okresu.
fn extract_scoreboard_quarters(
    home_periods: &[ScoreboardPeriod],
    away_periods: &[ScoreboardPeriod],
) -> Vec<(i32, i32)> {
    let mut home_map: BTreeMap<i32, i32> = BTreeMap::new();
    for p in home_periods {
        if p.period > 0 {
            home_map.insert(p.period, p.score);
        }
    }
    let mut away_map: BTreeMap<i32, i32> = BTreeMap::new();
    for p in away_periods {
        if p.period > 0 {
            away_map.insert(p.period, p.score);
        }
    }

    home_map
        .into_iter()
        .filter_map(|(period, h)| away_map.get(&period).map(|&a| (h, a)))
        .collect()
}

/// Parsuje odpowiedź `https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json`.
pub fn parse_nba_scoreboard(json: &str) -> AppResult<Vec<IngestedMatch>> {
    let root: ScoreboardRoot = serde_json::from_str(json)
        .map_err(|e| AppError::ExternalData(format!("NBA CDN todaysScoreboard: {e}")))?;

    let mut result = Vec::with_capacity(root.scoreboard.games.len());
    for game in root.scoreboard.games {
        let Some(season_type) = nba_season_type_from_game_id(&game.game_id) else {
            continue;
        };
        let (Some(home), Some(away)) = (
            build_nba_cdn_participant(
                game.home_team.team_id,
                game.home_team.team_city.as_deref(),
                game.home_team.team_name.as_deref(),
                game.home_team.team_tricode.as_deref(),
            ),
            build_nba_cdn_participant(
                game.away_team.team_id,
                game.away_team.team_city.as_deref(),
                game.away_team.team_name.as_deref(),
                game.away_team.team_tricode.as_deref(),
            ),
        ) else {
            continue;
        };

        let us_game_date = extract_us_game_date(
            game.game_et.as_deref(),
            root.scoreboard.game_date.as_deref(),
        );
        let match_date = game
            .game_time_utc
            .as_deref()
            .and_then(|raw| DateTime::parse_from_rfc3339(raw).ok())
            .map(|dt| dt.with_timezone(&Utc))
            .or_else(|| {
                us_game_date
                    .as_deref()
                    .and_then(|d| NaiveDate::parse_from_str(d, "%Y-%m-%d").ok())
                    .map(|d| d.and_time(NaiveTime::MIN).and_utc())
            });
        let Some(match_date) = match_date else {
            continue;
        };

        let status = map_nba_cdn_status(game.game_status, &game.game_status_text, None);
        let finished = status == "FINISHED";
        let scores = if finished {
            game.home_team.score.zip(game.away_team.score)
        } else {
            None
        };
        let quarters = if finished {
            extract_scoreboard_quarters(&game.home_team.periods, &game.away_team.periods)
        } else {
            vec![]
        };
        let overtime = finished
            && (game.period.unwrap_or(0) > REGULATION_PERIODS
                || quarters.len() > REGULATION_PERIODS as usize
                || game.game_status_text.to_ascii_uppercase().contains("OT"));
        let season = season_from_nba_game_id(&game.game_id)
            .unwrap_or_else(|| full_season_label(season_start_year(match_date)));

        result.push(IngestedMatch {
            sport: "BASKETBALL",
            competition_code: "NBA".to_string(),
            competition_name: "NBA".to_string(),
            competition_country: Some("USA".to_string()),
            season,
            match_date,
            status: status.to_string(),
            home,
            away,
            home_score: scores.map(|(h, _)| h),
            away_score: scores.map(|(_, a)| a),
            winner: scores
                .and_then(|(h, a)| winner_from_scores(h, a, false))
                .map(str::to_string),
            details: MatchDetails::Basketball {
                quarters,
                overtime,
                game_date: us_game_date,
                is_neutral_site: game.is_neutral,
                season_type: Some(season_type.to_string()),
                home_stats: None,
                away_stats: None,
            },
            external_ids: json!({ "nba_game_id": game.game_id }),
        });
    }

    Ok(result)
}

/// Pobiera i zapisuje cały terminarz bieżącego sezonu z `cdn.nba.com/static/json/staticData/scheduleLeagueV2.json`.
pub async fn sync_nba_schedule(state: &AppState) -> AppResult<usize> {
    let timeout = Duration::from_secs(state.config.nba_stats_timeout_secs.max(10));
    let body = fetch_text_with_timeout(
        &state.nba_stats_client,
        NBA_CDN_SCHEDULE_URL,
        &NBA_STATS_HEADERS,
        timeout,
        &NBA_STATS_RETRY_DELAYS,
    )
    .await?;
    let matches = parse_nba_schedule(&body)?;
    store_matches(&state.db, &matches).await
}

/// Pobiera i zapisuje dzisiejszy scoreboard (statusy LIVE oraz kwarty) z `todaysScoreboard_00.json`.
pub async fn sync_nba_scoreboard(state: &AppState) -> AppResult<usize> {
    let timeout = Duration::from_secs(state.config.nba_stats_timeout_secs.max(10));
    let body = fetch_text_with_timeout(
        &state.nba_stats_client,
        NBA_CDN_SCOREBOARD_URL,
        &NBA_STATS_HEADERS,
        timeout,
        &NBA_STATS_RETRY_DELAYS,
    )
    .await?;
    let matches = parse_nba_scoreboard(&body)?;
    store_matches(&state.db, &matches).await
}
