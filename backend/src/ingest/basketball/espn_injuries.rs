// src/ingest/basketball/espn_injuries.rs
//! Publiczne, bezkluczowe API ESPN dla bieżącego raportu kontuzji i zawieszeń NBA
//! (`https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries`).

use std::collections::{BTreeMap, HashMap};

use chrono::{DateTime, NaiveDate, NaiveDateTime, Utc};
use serde::Deserialize;
use sqlx::PgPool;

use super::{nba_team_code_from_name, normalize_nba_team_code, normalize_nba_team_name};
use crate::{
    error::{AppError, AppResult},
    ingest::fetch_text,
    state::AppState,
};

/// Publiczny endpoint ESPN zwracający listę aktualnych kontuzji i zawieszeń dla całej ligi NBA.
pub const ESPN_NBA_INJURIES_URL: &str =
    "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries";

/// Sparsowany wpis raportu kontuzji / nieobecności zawodnika NBA.
#[derive(Debug, Clone, PartialEq)]
pub struct IngestedNbaInjury {
    pub espn_player_id: Option<String>,
    pub player_name: String,
    pub team_short_code: String,
    pub team_name: String,
    pub status: String,
    pub raw_status: String,
    pub injury_type: Option<String>,
    pub return_date: Option<NaiveDate>,
    pub short_comment: Option<String>,
    pub reported_at: Option<DateTime<Utc>>,
}

#[derive(Debug, Deserialize)]
struct EspnInjuriesResponse {
    #[serde(default)]
    injuries: Vec<EspnTeamInjuries>,
}

#[derive(Debug, Deserialize)]
struct EspnTeamInjuries {
    #[serde(rename = "displayName", default)]
    display_name: String,
    #[serde(default)]
    injuries: Vec<EspnInjuryItem>,
}

#[derive(Debug, Deserialize)]
struct EspnInjuryItem {
    #[serde(default)]
    status: String,
    #[serde(default)]
    date: Option<String>,
    #[serde(rename = "shortComment", default)]
    short_comment: Option<String>,
    #[serde(default)]
    athlete: Option<EspnAthlete>,
    #[serde(default)]
    details: Option<EspnInjuryDetails>,
}

#[derive(Debug, Deserialize)]
struct EspnAthlete {
    #[serde(rename = "displayName", default)]
    display_name: String,
    #[serde(default)]
    links: Vec<EspnLink>,
    #[serde(default)]
    team: Option<EspnAthleteTeam>,
}

#[derive(Debug, Deserialize)]
struct EspnLink {
    #[serde(default)]
    href: String,
}

#[derive(Debug, Deserialize)]
struct EspnAthleteTeam {
    #[serde(default)]
    abbreviation: Option<String>,
    #[serde(rename = "displayName", default)]
    display_name: Option<String>,
}

#[derive(Debug, Deserialize)]
struct EspnInjuryDetails {
    #[serde(rename = "type", default)]
    injury_type: Option<String>,
    #[serde(rename = "returnDate", default)]
    return_date: Option<String>,
}

/// Normalizuje status nieobecności z ESPN (`Out`, `Day-To-Day`, `Suspension`, `Doubtful`, `Questionable`, `Probable`).
pub fn normalize_espn_injury_status(raw: &str) -> String {
    let trimmed = raw.trim();
    let lowered = trimmed.to_ascii_lowercase();
    if lowered == "out" || lowered == "injury_status_out" {
        "OUT".to_string()
    } else if lowered.contains("susp") {
        "SUSPENSION".to_string()
    } else if lowered == "doubtful" || lowered == "injury_status_doubtful" {
        "DOUBTFUL".to_string()
    } else if lowered == "questionable" || lowered == "injury_status_questionable" {
        "QUESTIONABLE".to_string()
    } else if matches!(
        lowered.as_str(),
        "day-to-day" | "day to day" | "daytoday" | "injury_status_daytoday"
    ) {
        "DAY_TO_DAY".to_string()
    } else if lowered == "probable" || lowered == "injury_status_probable" {
        "PROBABLE".to_string()
    } else if trimmed.is_empty() {
        "UNKNOWN".to_string()
    } else {
        trimmed.to_ascii_uppercase().replace(['-', ' '], "_")
    }
}

/// Parsuje znacznik czasu ESPN (obsługuje pełny RFC 3339 oraz skrócony format bez sekund `"2026-11-29T02:13Z"`).
fn parse_espn_timestamp(raw: &str) -> Option<DateTime<Utc>> {
    let trimmed = raw.trim();
    DateTime::parse_from_rfc3339(trimmed)
        .ok()
        .map(|dt| dt.with_timezone(&Utc))
        .or_else(|| {
            NaiveDateTime::parse_from_str(trimmed, "%Y-%m-%dT%H:%MZ")
                .ok()
                .map(|dt| dt.and_utc())
        })
        .or_else(|| {
            NaiveDateTime::parse_from_str(trimmed, "%Y-%m-%dT%H:%M:%SZ")
                .ok()
                .map(|dt| dt.and_utc())
        })
}

/// Wyciąga numeryczne ID gracza ESPN z linku profilu (np. `.../id/3146557/jock-landale` → `"3146557"`).
fn extract_espn_player_id(links: &[EspnLink]) -> Option<String> {
    for link in links {
        if let Some((_, rest)) = link.href.split_once("/id/") {
            let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
            if !digits.is_empty() {
                return Some(digits);
            }
        }
    }
    None
}

/// Parsuje odpowiedź `https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries`.
///
/// Normalizuje nazwy drużyn (`LA Clippers` → `Los Angeles Clippers`), 6 niestandardowych kodów ESPN
/// (`GS`→`GSW`, `NO`→`NOP`, `NY`→`NYK`, `SA`→`SAS`, `UTAH`→`UTA`, `WSH`→`WAS`), statusy (w tym `Suspension`)
/// oraz daty bez sekund.
pub fn parse_espn_nba_injuries(json: &str) -> AppResult<Vec<IngestedNbaInjury>> {
    let resp: EspnInjuriesResponse = serde_json::from_str(json)
        .map_err(|e| AppError::ExternalData(format!("ESPN NBA Injuries: {e}")))?;

    // Deduplikacja po `(team_short_code, player_name)` z preferencją nowszego wpisu.
    let mut dedup: BTreeMap<(String, String), IngestedNbaInjury> = BTreeMap::new();

    for team_block in resp.injuries {
        for item in team_block.injuries {
            let Some(athlete) = item.athlete else {
                continue;
            };
            let player_name = athlete.display_name.trim();
            if player_name.is_empty() {
                continue;
            }

            let raw_team_name = athlete
                .team
                .as_ref()
                .and_then(|t| t.display_name.as_deref())
                .filter(|s| !s.trim().is_empty())
                .unwrap_or(&team_block.display_name);
            let team_name = normalize_nba_team_name(raw_team_name).to_string();

            let team_short_code = athlete
                .team
                .as_ref()
                .and_then(|t| t.abbreviation.as_deref())
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(normalize_nba_team_code)
                .or_else(|| nba_team_code_from_name(&team_name).map(str::to_string));
            let Some(team_short_code) = team_short_code else {
                continue;
            };

            let raw_status = item.status.trim().to_string();
            let status = normalize_espn_injury_status(&raw_status);
            let reported_at = item.date.as_deref().and_then(parse_espn_timestamp);
            let injury_type = item
                .details
                .as_ref()
                .and_then(|d| d.injury_type.as_deref())
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(str::to_string);
            let return_date = item
                .details
                .as_ref()
                .and_then(|d| d.return_date.as_deref())
                .and_then(|d| d.get(..10))
                .and_then(|d| NaiveDate::parse_from_str(d, "%Y-%m-%d").ok());
            let short_comment = item
                .short_comment
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(str::to_string);
            let espn_player_id = extract_espn_player_id(&athlete.links);

            let entry = IngestedNbaInjury {
                espn_player_id,
                player_name: player_name.to_string(),
                team_short_code: team_short_code.clone(),
                team_name,
                status,
                raw_status,
                injury_type,
                return_date,
                short_comment,
                reported_at,
            };

            let key = (team_short_code, entry.player_name.clone());
            match dedup.get(&key) {
                Some(existing) if existing.reported_at > entry.reported_at => {}
                _ => {
                    dedup.insert(key, entry);
                }
            }
        }
    }

    Ok(dedup.into_values().collect())
}

/// Atomowo podmienia bieżący snapshot kontuzji NBA w tabeli `nba_player_injuries`.
///
/// Pełna podmiana (`DELETE` + `INSERT`) w jednej transakcji gwarantuje, że zawodnicy
/// wracający po kontuzji automatycznie znikają z raportu, a błąd pobrania z ESPN nie czyści tabeli.
pub async fn store_nba_injuries(db: &PgPool, rows: &[IngestedNbaInjury]) -> AppResult<usize> {
    let mut tx = db.begin().await?;

    let team_rows: Vec<(String, i32)> = sqlx::query_as(
        r#"
        SELECT UPPER(short_code), id
        FROM participants
        WHERE sport = 'BASKETBALL' AND short_code IS NOT NULL
        "#,
    )
    .fetch_all(&mut *tx)
    .await?;
    let team_map: HashMap<String, i32> = team_rows.into_iter().collect();

    sqlx::query("DELETE FROM nba_player_injuries")
        .execute(&mut *tx)
        .await?;

    for row in rows {
        let team_participant_id = team_map.get(&row.team_short_code).copied();
        sqlx::query(
            r#"
            INSERT INTO nba_player_injuries (
                espn_player_id, player_name, team_short_code, team_name, team_participant_id,
                status, raw_status, injury_type, return_date, short_comment, reported_at, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, NOW())
            ON CONFLICT (team_short_code, player_name) DO UPDATE SET
                espn_player_id = EXCLUDED.espn_player_id,
                team_name = EXCLUDED.team_name,
                team_participant_id = COALESCE(EXCLUDED.team_participant_id, nba_player_injuries.team_participant_id),
                status = EXCLUDED.status,
                raw_status = EXCLUDED.raw_status,
                injury_type = EXCLUDED.injury_type,
                return_date = EXCLUDED.return_date,
                short_comment = EXCLUDED.short_comment,
                reported_at = EXCLUDED.reported_at,
                updated_at = NOW()
            "#,
        )
        .bind(&row.espn_player_id)
        .bind(&row.player_name)
        .bind(&row.team_short_code)
        .bind(&row.team_name)
        .bind(team_participant_id)
        .bind(&row.status)
        .bind(&row.raw_status)
        .bind(&row.injury_type)
        .bind(row.return_date)
        .bind(&row.short_comment)
        .bind(row.reported_at)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(rows.len())
}

/// Pobiera bieżący raport kontuzji NBA z ESPN i podmienia snapshot w PostgreSQL.
pub async fn sync_nba_injuries(state: &AppState) -> AppResult<usize> {
    let body = fetch_text(&state.http_client, ESPN_NBA_INJURIES_URL, &[]).await?;
    let rows = parse_espn_nba_injuries(&body)?;
    store_nba_injuries(&state.db, &rows).await
}
