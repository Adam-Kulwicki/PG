// src/ingest/hockey/nhl_api.rs
//! Klient i parser publicznego, bezkluczowego API NHL (`https://api-web.nhle.com/v1/schedule/{YYYY-MM-DD}`).

use std::time::Duration;

use chrono::{DateTime, NaiveDate, NaiveTime, Utc};
use serde::Deserialize;
use serde_json::json;

use super::teams::{normalize_nhl_team_code, resolve_nhl_team_name};
use crate::{
    error::{AppError, AppResult},
    ingest::{
        full_season_label, season_start_year, winner_from_scores, IngestedMatch,
        IngestedParticipant,
    },
    models::match_model::MatchDetails,
};

/// Bazowy adres publicznego API NHL (bez klucza API).
pub const NHL_API_BASE_URL: &str = "https://api-web.nhle.com/v1";

/// Limit czasu pojedynczego zapytania HTTP do API NHL.
pub const NHL_REQUEST_TIMEOUT: Duration = Duration::from_secs(30);

/// Krótka pauza między kolejnymi zapytaniami tygodniowymi (ochrona przed limitami CDN).
pub const NHL_REQUEST_DELAY: Duration = Duration::from_millis(200);

/// Kolejne czasy oczekiwania przed ponowieniem nieudanego zapytania do API NHL.
pub const NHL_RETRY_DELAYS: [Duration; 3] = [
    Duration::from_secs(2),
    Duration::from_secs(5),
    Duration::from_secs(15),
];

/// Kod typu meczu NHL oznaczający sezon regularny (`Regular Season`).
pub const NHL_GAME_TYPE_REGULAR: i32 = 2;

/// Kod typu meczu NHL oznaczający fazę play-off (`Playoffs`).
pub const NHL_GAME_TYPE_PLAYOFFS: i32 = 3;

/// Mnożnik kodujący 8-cyfrowy identyfikator sezonu NHL (`start_year * 10_000 + end_year`, np. `20242025`).
const NHL_SEASON_YEAR_MULTIPLIER: i32 = 10_000;

/// Minimalny obsługiwany rok sezonu NHL do walidacji kodu `YYYYYYYY`.
const NHL_MIN_SEASON_YEAR: i32 = 1917;

/// Maksymalny obsługiwany rok sezonu NHL do walidacji kodu `YYYYYYYY`.
const NHL_MAX_SEASON_YEAR: i32 = 2100;

/// Wynik parsowania pojedynczej strony tygodniowego terminarza `/v1/schedule/{YYYY-MM-DD}`.
#[derive(Debug, Clone)]
pub struct NhlSchedulePage {
    /// Znormalizowane mecze (`Regular Season` i `Playoffs`) pasujące do oczekiwanego sezonu.
    pub matches: Vec<IngestedMatch>,
    /// Kolejna data paginacji (`nextStartDate`), jeśli zwrócona przez API.
    pub next_start_date: Option<NaiveDate>,
    /// Czy na stronie wystąpił jakikolwiek mecz (w tym przedsezonowy) z oczekiwanego sezonu.
    pub has_expected_season: bool,
    /// Czy na stronie wystąpił jakikolwiek mecz z sezonu późniejszego niż oczekiwany.
    pub has_newer_season: bool,
}

/// Buduje adres endpointu tygodniowego terminarza NHL dla wskazanej daty.
pub fn build_nhl_schedule_url(date: NaiveDate) -> String {
    format!("{NHL_API_BASE_URL}/schedule/{}", date.format("%Y-%m-%d"))
}

/// Zamienia rok rozpoczęcia sezonu (np. `2024`) na 8-cyfrowy kod NHL (`20242025`).
pub fn build_nhl_season_code(start_year: i32) -> i32 {
    start_year * NHL_SEASON_YEAR_MULTIPLIER + (start_year + 1)
}

/// Zamienia 8-cyfrowy kod sezonu NHL (`20242025`) na etykietę bazy danych (`"2024-2025"`).
/// Zwraca `None`, gdy kod nie reprezentuje dwóch kolejnych lat z prawidłowego zakresu.
pub fn format_nhl_season(nhl_season: i32) -> Option<String> {
    let start_year = nhl_season / NHL_SEASON_YEAR_MULTIPLIER;
    let end_year = nhl_season % NHL_SEASON_YEAR_MULTIPLIER;
    let is_valid_range = (NHL_MIN_SEASON_YEAR..=NHL_MAX_SEASON_YEAR).contains(&start_year)
        && end_year == start_year + 1;
    is_valid_range.then(|| full_season_label(start_year))
}

/// Mapuje numeryczny `gameType` z API NHL na etykietę typu rozgrywek.
///
/// Obsługuje wyłącznie `2` (`Regular Season`) i `3` (`Playoffs`); mecze przedsezonowe (`1`),
/// All-Star (`4`) i turnieje specjalne zwracają `None` i są pomijane.
pub fn resolve_nhl_season_type(game_type: i32) -> Option<&'static str> {
    match game_type {
        NHL_GAME_TYPE_REGULAR => Some("Regular Season"),
        NHL_GAME_TYPE_PLAYOFFS => Some("Playoffs"),
        _ => None,
    }
}

/// Mapuje `gameState` oraz opcjonalne `gameScheduleState` z API NHL na statusy bazy danych.
pub fn map_nhl_status(game_state: &str, schedule_state: Option<&str>) -> &'static str {
    if let Some(raw_schedule_state) = schedule_state {
        let normalized_schedule = raw_schedule_state.trim().to_ascii_uppercase();
        if normalized_schedule == "PPD"
            || normalized_schedule == "SUSP"
            || normalized_schedule.contains("POSTPONE")
        {
            return "POSTPONED";
        }
        if normalized_schedule == "CNCL" || normalized_schedule.contains("CANCEL") {
            return "CANCELLED";
        }
    }

    match game_state.trim().to_ascii_uppercase().as_str() {
        "FINAL" | "OFF" => "FINISHED",
        "LIVE" | "CRIT" => "LIVE",
        _ => "SCHEDULED",
    }
}

/// Normalizuje sposób zakończenia meczu NHL do zbioru `REG`, `OT` lub `SO`.
/// Zwraca `None` dla nieznanych lub pustych wartości.
pub fn normalize_nhl_outcome_type(raw_outcome: &str) -> Option<&'static str> {
    match raw_outcome.trim().to_ascii_uppercase().as_str() {
        "REG" => Some("REG"),
        "OT" => Some("OT"),
        "SO" => Some("SO"),
        _ => None,
    }
}

/// Pole tekstowe w API NHL może występować jako obiekt lokalizowany `{"default": "..."}` lub czysty string.
#[derive(Debug, Deserialize)]
#[serde(untagged)]
enum LocalizedText {
    Plain(String),
    Localized { default: String },
}

impl LocalizedText {
    fn as_str(&self) -> &str {
        match self {
            Self::Plain(value) => value.as_str(),
            Self::Localized { default } => default.as_str(),
        }
    }
}

/// Identyfikator sezonu w API NHL może być liczbą (`20242025`) lub napisem (`"20242025"`).
#[derive(Debug, Deserialize)]
#[serde(untagged)]
enum SeasonValue {
    Number(i32),
    Text(String),
}

impl SeasonValue {
    fn as_i32(&self) -> Option<i32> {
        match self {
            Self::Number(value) => Some(*value),
            Self::Text(raw) => raw.trim().parse::<i32>().ok(),
        }
    }
}

#[derive(Debug, Deserialize)]
struct NhlScheduleResponse {
    #[serde(rename = "nextStartDate", default)]
    next_start_date: Option<String>,
    #[serde(rename = "gameWeek", default)]
    game_week: Vec<NhlGameDay>,
}

#[derive(Debug, Deserialize)]
struct NhlGameDay {
    #[serde(default)]
    date: Option<String>,
    #[serde(default)]
    games: Vec<NhlScheduleGame>,
}

#[derive(Debug, Deserialize)]
struct NhlScheduleGame {
    id: i64,
    #[serde(default)]
    season: Option<SeasonValue>,
    #[serde(rename = "gameType", default)]
    game_type: i32,
    #[serde(rename = "startTimeUTC", default)]
    start_time_utc: Option<String>,
    #[serde(rename = "neutralSite", default)]
    neutral_site: Option<bool>,
    #[serde(rename = "gameState", default)]
    game_state: String,
    #[serde(rename = "gameScheduleState", default)]
    game_schedule_state: Option<String>,
    #[serde(rename = "awayTeam")]
    away_team: NhlScheduleTeam,
    #[serde(rename = "homeTeam")]
    home_team: NhlScheduleTeam,
    #[serde(rename = "periodDescriptor", default)]
    period_descriptor: Option<NhlPeriodDescriptor>,
    #[serde(rename = "gameOutcome", default)]
    game_outcome: Option<NhlGameOutcome>,
}

#[derive(Debug, Deserialize)]
struct NhlScheduleTeam {
    #[serde(default)]
    id: i64,
    #[serde(default)]
    abbrev: Option<String>,
    #[serde(rename = "placeName", default)]
    place_name: Option<LocalizedText>,
    #[serde(rename = "commonName", default)]
    common_name: Option<LocalizedText>,
    #[serde(default)]
    score: Option<i32>,
}

#[derive(Debug, Deserialize)]
struct NhlPeriodDescriptor {
    #[serde(rename = "periodType", default)]
    period_type: Option<String>,
}

#[derive(Debug, Deserialize)]
struct NhlGameOutcome {
    #[serde(rename = "lastPeriodType", default)]
    last_period_type: Option<String>,
}

/// Sprawdza, czy kod drużyny oznacza nieobsadzone miejsce drabinkowe (`TBD`).
fn is_tbd_team_code(code: &str) -> bool {
    code.is_empty() || code.eq_ignore_ascii_case("TBD")
}

/// Buduje uczestnika NHL z walidacją ID, kodu i nazwy; zwraca `None` dla drużyn TBD.
fn build_nhl_participant(team: &NhlScheduleTeam) -> Option<IngestedParticipant> {
    if team.id <= 0 {
        return None;
    }

    let raw_abbrev = team.abbrev.as_deref().map(str::trim)?;
    if is_tbd_team_code(raw_abbrev) {
        return None;
    }

    let short_code = normalize_nhl_team_code(raw_abbrev);
    let canonical_name = resolve_nhl_team_name(
        &short_code,
        team.place_name.as_ref().map(LocalizedText::as_str),
        team.common_name.as_ref().map(LocalizedText::as_str),
    )?;

    let mut participant = IngestedParticipant::new(canonical_name, Some(short_code));
    participant.metadata = json!({ "nhl_team_id": team.id });
    Some(participant)
}

/// Parsuje datę ligową `"YYYY-MM-DD"` z obiektu dnia tygodnia.
fn parse_league_date(raw_date: Option<&str>) -> Option<NaiveDate> {
    let trimmed = raw_date?.trim();
    NaiveDate::parse_from_str(trimmed, "%Y-%m-%d").ok()
}

/// Wyznacza sposób zakończenia zakończonego meczu NHL (`REG`, `OT`, `SO`).
fn extract_outcome_type(game: &NhlScheduleGame) -> Option<String> {
    let from_outcome = game
        .game_outcome
        .as_ref()
        .and_then(|outcome| outcome.last_period_type.as_deref())
        .and_then(normalize_nhl_outcome_type);

    // Fallback na `periodDescriptor.periodType` dla starszych lub niepełnych odpowiedzi bez `gameOutcome`.
    let resolved = from_outcome.or_else(|| {
        game.period_descriptor
            .as_ref()
            .and_then(|descriptor| descriptor.period_type.as_deref())
            .and_then(normalize_nhl_outcome_type)
    });

    resolved.map(str::to_string)
}

/// Parsuje odpowiedź `https://api-web.nhle.com/v1/schedule/{YYYY-MM-DD}`.
///
/// Gdy `expected_season_code` jest `Some(code)` (np. `20242025`), zwraca wyłącznie mecze
/// należące do tego sezonu i raportuje obecność nowszych sezonów pod zatrzymanie paginacji.
pub fn parse_nhl_schedule_page(
    json_body: &str,
    expected_season_code: Option<i32>,
) -> AppResult<NhlSchedulePage> {
    let root: NhlScheduleResponse = serde_json::from_str(json_body)
        .map_err(|err| AppError::ExternalData(format!("NHL API schedule: {err}")))?;

    let next_start_date = parse_league_date(root.next_start_date.as_deref());
    let mut matches = Vec::new();
    let mut has_expected_season = false;
    let mut has_newer_season = false;

    for day in root.game_week {
        let day_date = parse_league_date(day.date.as_deref());

        for game in day.games {
            let game_season_code = game.season.as_ref().and_then(SeasonValue::as_i32);

            if let Some(expected) = expected_season_code {
                match game_season_code {
                    Some(code) if code == expected => has_expected_season = true,
                    Some(code) if code > expected => {
                        has_newer_season = true;
                        continue;
                    }
                    Some(_) => continue,
                    None => continue,
                }
            }

            if game.id <= 0 {
                continue;
            }

            let Some(season_type) = resolve_nhl_season_type(game.game_type) else {
                continue;
            };

            let (Some(home), Some(away)) = (
                build_nhl_participant(&game.home_team),
                build_nhl_participant(&game.away_team),
            ) else {
                continue;
            };

            let match_date = game
                .start_time_utc
                .as_deref()
                .and_then(|raw| DateTime::parse_from_rfc3339(raw).ok())
                .map(|dt| dt.with_timezone(&Utc))
                .or_else(|| day_date.map(|date| date.and_time(NaiveTime::MIN).and_utc()));
            let Some(match_date) = match_date else {
                continue;
            };

            let game_date = day_date
                .map(|date| date.format("%Y-%m-%d").to_string())
                .or_else(|| Some(match_date.format("%Y-%m-%d").to_string()));

            let status = map_nhl_status(&game.game_state, game.game_schedule_state.as_deref());
            let is_finished = status == "FINISHED";

            // Wyniki i zwycięzcę zapisujemy wyłącznie po zakończeniu meczu, aby nie rozliczać spotkań LIVE.
            let scores = if is_finished {
                game.home_team.score.zip(game.away_team.score)
            } else {
                None
            };
            let winner = scores
                .and_then(|(home_goals, away_goals)| {
                    winner_from_scores(home_goals, away_goals, false)
                })
                .map(str::to_string);
            let outcome_type = if is_finished {
                extract_outcome_type(&game)
            } else {
                None
            };

            let season = game_season_code
                .and_then(format_nhl_season)
                .unwrap_or_else(|| full_season_label(season_start_year(match_date)));

            matches.push(IngestedMatch {
                sport: "HOCKEY",
                competition_code: "NHL".to_string(),
                competition_name: "NHL".to_string(),
                competition_country: Some("North America".to_string()),
                season,
                match_date,
                status: status.to_string(),
                home,
                away,
                home_score: scores.map(|(home_goals, _)| home_goals),
                away_score: scores.map(|(_, away_goals)| away_goals),
                winner,
                details: MatchDetails::Hockey {
                    outcome_type,
                    game_date,
                    season_type: Some(season_type.to_string()),
                    is_neutral_site: game.neutral_site,
                },
                external_ids: json!({ "nhl_game_id": game.id }),
            });
        }
    }

    Ok(NhlSchedulePage {
        matches,
        next_start_date,
        has_expected_season,
        has_newer_season,
    })
}
