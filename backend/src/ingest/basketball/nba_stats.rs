// src/ingest/basketball/nba_stats.rs
//! Klient i parsery dla `stats.nba.com`:
//! - `teamgamelogs` (`Base` + `Advanced`, 30 metryk drużynowych na mecz),
//! - `leaguedashplayerstats` (`Advanced`, `PerGame`, 10 metryk zawodników pod `prepare_data.py`).

use std::{
    collections::{BTreeMap, HashMap},
    time::Duration,
};

use chrono::{DateTime, NaiveDate, NaiveDateTime, NaiveTime, Utc};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::PgPool;

use super::{normalize_nba_team_code, normalize_nba_team_name};
use crate::{
    error::{AppError, AppResult},
    ingest::{
        fetch_text_with_timeout, normalize_season_label, short_season_label, store_matches,
        winner_from_scores, IngestedMatch, IngestedParticipant,
    },
    models::match_model::{BasketballTeamStats, MatchDetails},
    state::AppState,
};

/// Kolejne czasy oczekiwania przed ponowieniem nieudanego zapytania do `stats.nba.com` / `cdn.nba.com`.
pub const NBA_STATS_RETRY_DELAYS: [Duration; 3] = [
    Duration::from_secs(3),
    Duration::from_secs(10),
    Duration::from_secs(30),
];

/// Typy rozgrywek NBA pobierane z `teamgamelogs` dla każdego sezonu.
const NBA_SEASON_TYPES: [&str; 2] = ["Regular Season", "Playoffs"];

/// Czas gry drużyny (w minutach) powyżej 50 oznacza co najmniej jedną dogrywkę
/// (drobne ułamki 48.03..48.4 zdarzają się w zwykłych meczach z zegara hali).
const OVERTIME_MIN_THRESHOLD: f64 = 50.0;

/// Nagłówki HTTP wymagane przez `stats.nba.com` i `cdn.nba.com` (zgodne z `nba_api`; bez `Host`, `Origin` i `x-nba-stats-*`).
pub const NBA_STATS_HEADERS: [(&str, &str); 10] = [
    (
        "User-Agent",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    ),
    ("Accept", "application/json, text/plain, */*"),
    ("Accept-Encoding", "gzip, deflate, br"),
    ("Accept-Language", "en-US,en;q=0.5"),
    ("Referer", "https://www.nba.com/"),
    ("Pragma", "no-cache"),
    ("Cache-Control", "no-cache"),
    (
        "Sec-Ch-Ua",
        r#""Not:A-Brand";v="99", "Google Chrome";v="145", "Chromium";v="145""#,
    ),
    ("Sec-Ch-Ua-Mobile", "?0"),
    ("Sec-Fetch-Dest", "empty"),
];

#[derive(Debug, Deserialize)]
struct NbaStatsResponse {
    #[serde(rename = "resultSets", default)]
    result_sets: Vec<NbaResultSet>,
}

#[derive(Debug, Deserialize)]
struct NbaResultSet {
    headers: Vec<String>,
    #[serde(rename = "rowSet")]
    row_set: Vec<Vec<Value>>,
}

/// 9 zaawansowanych metryk z `MeasureType=Advanced` łączonych z wierszami `Base`.
#[derive(Debug, Clone, Copy, Default)]
struct AdvMetrics {
    off_rating: Option<f64>,
    def_rating: Option<f64>,
    net_rating: Option<f64>,
    pace: Option<f64>,
    efg_pct: Option<f64>,
    ts_pct: Option<f64>,
    tm_tov_pct: Option<f64>,
    oreb_pct: Option<f64>,
    pie: Option<f64>,
}

/// Sparsowany wiersz jednej drużyny z jednego meczu NBA przed sparowaniem gospodarz/gość.
#[derive(Debug)]
struct NbaTeamGameRow {
    season_year: String,
    team_id: i64,
    team_abbr: Option<String>,
    team_name: String,
    match_date: DateTime<Utc>,
    game_date_str: String,
    matchup: String,
    pts: i32,
    stats: BasketballTeamStats,
}

/// Sparsowany wiersz statystyk sezonowych zawodnika NBA (`leaguedashplayerstats` Advanced PerGame).
#[derive(Debug, Clone, PartialEq)]
pub struct IngestedNbaPlayerStats {
    pub season: String,
    pub nba_player_id: i64,
    pub player_name: String,
    pub team_short_code: String,
    pub gp: i32,
    pub min: f64,
    pub off_rating: Option<f64>,
    pub def_rating: Option<f64>,
    pub net_rating: Option<f64>,
    pub pie: Option<f64>,
    pub usg_pct: Option<f64>,
}

/// Buduje dokładny adres `stats.nba.com/stats/teamgamelogs` z zestawem 21 parametrów query.
pub fn nba_team_gamelogs_url(season_short: &str, season_type: &str, measure_type: &str) -> String {
    let encoded_type = season_type.replace(' ', "+");
    format!(
        "https://stats.nba.com/stats/teamgamelogs?DateFrom=&DateTo=&GameSegment=&LastNGames=&LeagueID=00&Location=&MeasureType={measure_type}&Month=&OpponentTeamID=&Outcome=&PORound=&PerMode=&Period=&PlayerID=&Season={season_short}&SeasonSegment=&SeasonType={encoded_type}&ShotClockRange=&TeamID=&VsConference=&VsDivision="
    )
}

/// Buduje zweryfikowany adres `stats.nba.com/stats/leaguedashplayerstats` (`Advanced`, `PerGame`, `Regular Season`).
pub fn nba_player_stats_url(season_short: &str) -> String {
    format!(
        "https://stats.nba.com/stats/leaguedashplayerstats?College=&Conference=&Country=&DateFrom=&DateTo=&Division=&DraftPick=&DraftYear=&GameScope=&GameSegment=&Height=&ISTRound=&LastNGames=0&LeagueID=00&Location=&MeasureType=Advanced&Month=0&OpponentTeamID=0&Outcome=&PORound=0&PaceAdjust=N&PerMode=PerGame&Period=0&PlayerExperience=&PlayerPosition=&PlusMinus=N&Rank=N&Season={season_short}&SeasonSegment=&SeasonType=Regular+Season&ShotClockRange=&StarterBench=&TeamID=0&VsConference=&VsDivision=&Weight="
    )
}

/// Buduje indeks nazw kolumn w `resultSets[0].headers` na wypadek zmiany ich kolejności przez API.
fn build_header_index(headers: &[String]) -> HashMap<&str, usize> {
    headers
        .iter()
        .enumerate()
        .map(|(idx, name)| (name.as_str(), idx))
        .collect()
}

/// Sprawdza, czy tabela wynikowa zawiera minimalny zestaw wymaganych kolumn.
fn require_headers(index: &HashMap<&str, usize>, required: &[&str], label: &str) -> AppResult<()> {
    for col in required {
        if !index.contains_key(col) {
            return Err(AppError::ExternalData(format!(
                "NBA Stats ({}): brak wymaganej kolumny {}",
                label, col
            )));
        }
    }
    Ok(())
}

fn row_value<'a>(row: &'a [Value], index: &HashMap<&str, usize>, col: &str) -> Option<&'a Value> {
    index.get(col).and_then(|&i| row.get(i))
}

fn row_str<'a>(row: &'a [Value], index: &HashMap<&str, usize>, col: &str) -> Option<&'a str> {
    row_value(row, index, col)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
}

fn row_i64(row: &[Value], index: &HashMap<&str, usize>, col: &str) -> Option<i64> {
    row_value(row, index, col)
        .and_then(|v| v.as_i64().or_else(|| v.as_f64().map(|f| f.round() as i64)))
}

fn row_f64(row: &[Value], index: &HashMap<&str, usize>, col: &str) -> Option<f64> {
    row_value(row, index, col)
        .and_then(Value::as_f64)
        .filter(|f| f.is_finite())
}

/// Parsuje `GAME_DATE` z `TeamGameLogs` (`"2025-04-13T00:00:00"` bez strefy lub `"2025-04-13"`).
fn parse_nba_game_date(raw: &str) -> Option<(DateTime<Utc>, String)> {
    let dt = NaiveDateTime::parse_from_str(raw, "%Y-%m-%dT%H:%M:%S")
        .ok()
        .map(|dt| dt.and_utc())
        .or_else(|| {
            raw.get(..10)
                .and_then(|d| NaiveDate::parse_from_str(d, "%Y-%m-%d").ok())
                .map(|d| d.and_time(NaiveTime::MIN).and_utc())
        })?;
    let date_str = raw
        .get(..10)
        .map(str::to_string)
        .unwrap_or_else(|| dt.format("%Y-%m-%d").to_string());
    Some((dt, date_str))
}

// ---------------------------------------------------------------------------
// TeamGameLogs (`Base` + `Advanced`)
// ---------------------------------------------------------------------------

/// Parsuje i łączy odpowiedzi `MeasureType=Base` oraz `MeasureType=Advanced` dla jednego typu sezonu.
///
/// Łączenie po `(GAME_ID, TEAM_ID)` działa jak `inner join` (zgodnie z `prepare_data.py`).
/// Mecze na terenie neutralnym (gdzie oba wiersze mają `" @ "`) porządkowane są deterministycznie
/// po `TEAM_ID` i oznaczane flagą `is_neutral_site: Some(true)`.
pub fn parse_nba_team_gamelogs(
    base_json: &str,
    adv_json: &str,
    season_type: &str,
) -> AppResult<Vec<IngestedMatch>> {
    let base_resp: NbaStatsResponse = serde_json::from_str(base_json)
        .map_err(|e| AppError::ExternalData(format!("NBA Stats Base: {}", e)))?;
    let adv_resp: NbaStatsResponse = serde_json::from_str(adv_json)
        .map_err(|e| AppError::ExternalData(format!("NBA Stats Advanced: {}", e)))?;

    let base_set = base_resp
        .result_sets
        .first()
        .ok_or_else(|| AppError::ExternalData("NBA Stats Base: brak resultSets".to_string()))?;
    let adv_set = adv_resp
        .result_sets
        .first()
        .ok_or_else(|| AppError::ExternalData("NBA Stats Advanced: brak resultSets".to_string()))?;

    // Na początku sezonu sekcja Playoffs ma puste `rowSet` – to poprawny stan, nie błąd.
    if base_set.row_set.is_empty() || adv_set.row_set.is_empty() {
        return Ok(Vec::new());
    }

    let base_idx = build_header_index(&base_set.headers);
    let adv_idx = build_header_index(&adv_set.headers);
    require_headers(
        &base_idx,
        &[
            "SEASON_YEAR",
            "TEAM_ID",
            "TEAM_NAME",
            "GAME_ID",
            "GAME_DATE",
            "MATCHUP",
            "PTS",
        ],
        "Base",
    )?;
    require_headers(&adv_idx, &["GAME_ID", "TEAM_ID"], "Advanced")?;

    let mut adv_map: HashMap<(String, i64), AdvMetrics> =
        HashMap::with_capacity(adv_set.row_set.len());
    for row in &adv_set.row_set {
        let (Some(game_id), Some(team_id)) = (
            row_str(row, &adv_idx, "GAME_ID"),
            row_i64(row, &adv_idx, "TEAM_ID"),
        ) else {
            continue;
        };
        adv_map.insert(
            (game_id.to_string(), team_id),
            AdvMetrics {
                off_rating: row_f64(row, &adv_idx, "OFF_RATING"),
                def_rating: row_f64(row, &adv_idx, "DEF_RATING"),
                net_rating: row_f64(row, &adv_idx, "NET_RATING"),
                pace: row_f64(row, &adv_idx, "PACE"),
                efg_pct: row_f64(row, &adv_idx, "EFG_PCT"),
                ts_pct: row_f64(row, &adv_idx, "TS_PCT"),
                tm_tov_pct: row_f64(row, &adv_idx, "TM_TOV_PCT"),
                oreb_pct: row_f64(row, &adv_idx, "OREB_PCT"),
                pie: row_f64(row, &adv_idx, "PIE"),
            },
        );
    }

    // `BTreeMap` porządkuje mecze stabilnie po `GAME_ID` przed końcowym sortowaniem po dacie.
    let mut games: BTreeMap<String, Vec<NbaTeamGameRow>> = BTreeMap::new();
    for row in &base_set.row_set {
        let (
            Some(season_year),
            Some(team_id),
            Some(team_name),
            Some(game_id),
            Some((match_date, game_date_str)),
            Some(matchup),
            Some(pts),
        ) = (
            row_str(row, &base_idx, "SEASON_YEAR"),
            row_i64(row, &base_idx, "TEAM_ID"),
            row_str(row, &base_idx, "TEAM_NAME"),
            row_str(row, &base_idx, "GAME_ID"),
            row_str(row, &base_idx, "GAME_DATE").and_then(parse_nba_game_date),
            row_str(row, &base_idx, "MATCHUP"),
            row_i64(row, &base_idx, "PTS").map(|p| p as i32),
        )
        else {
            continue;
        };

        let Some(&adv) = adv_map.get(&(game_id.to_string(), team_id)) else {
            continue;
        };

        let stats = BasketballTeamStats {
            min: row_f64(row, &base_idx, "MIN"),
            fgm: row_f64(row, &base_idx, "FGM"),
            fga: row_f64(row, &base_idx, "FGA"),
            fg_pct: row_f64(row, &base_idx, "FG_PCT"),
            fg3m: row_f64(row, &base_idx, "FG3M"),
            fg3a: row_f64(row, &base_idx, "FG3A"),
            fg3_pct: row_f64(row, &base_idx, "FG3_PCT"),
            ftm: row_f64(row, &base_idx, "FTM"),
            fta: row_f64(row, &base_idx, "FTA"),
            ft_pct: row_f64(row, &base_idx, "FT_PCT"),
            oreb: row_f64(row, &base_idx, "OREB"),
            dreb: row_f64(row, &base_idx, "DREB"),
            reb: row_f64(row, &base_idx, "REB"),
            ast: row_f64(row, &base_idx, "AST"),
            tov: row_f64(row, &base_idx, "TOV"),
            stl: row_f64(row, &base_idx, "STL"),
            blk: row_f64(row, &base_idx, "BLK"),
            blka: row_f64(row, &base_idx, "BLKA"),
            pf: row_f64(row, &base_idx, "PF"),
            pfd: row_f64(row, &base_idx, "PFD"),
            plus_minus: row_f64(row, &base_idx, "PLUS_MINUS"),
            off_rating: adv.off_rating,
            def_rating: adv.def_rating,
            net_rating: adv.net_rating,
            pace: adv.pace,
            efg_pct: adv.efg_pct,
            ts_pct: adv.ts_pct,
            tm_tov_pct: adv.tm_tov_pct,
            oreb_pct: adv.oreb_pct,
            pie: adv.pie,
        };

        games
            .entry(game_id.to_string())
            .or_default()
            .push(NbaTeamGameRow {
                season_year: season_year.to_string(),
                team_id,
                team_abbr: row_str(row, &base_idx, "TEAM_ABBREVIATION")
                    .map(normalize_nba_team_code),
                team_name: team_name.to_string(),
                match_date,
                game_date_str,
                matchup: matchup.to_string(),
                pts,
                stats,
            });
    }

    let mut result = Vec::with_capacity(games.len());
    for (game_id, mut rows) in games {
        if rows.len() != 2 {
            tracing::warn!(
                game_id = %game_id,
                rows = rows.len(),
                "Pominięto mecz NBA Stats z niekompletną parą drużyn"
            );
            continue;
        }
        let second = rows.pop().expect("zweryfikowano dokładnie 2 wiersze");
        let first = rows.pop().expect("zweryfikowano dokładnie 2 wiersze");

        let first_home = first.matchup.contains(" vs. ");
        let second_home = second.matchup.contains(" vs. ");
        let is_neutral = first_home == second_home;
        let (home, away) = match (first_home, second_home) {
            (true, false) => (first, second),
            (false, true) => (second, first),
            // Mecze na terenie neutralnym mają oba wiersze z `" @ "` – wybieramy stronę po TEAM_ID.
            _ if first.team_id <= second.team_id => (first, second),
            _ => (second, first),
        };

        let mut home_participant =
            IngestedParticipant::new(normalize_nba_team_name(&home.team_name), home.team_abbr);
        home_participant.metadata = json!({ "nba_team_id": home.team_id });

        let mut away_participant =
            IngestedParticipant::new(normalize_nba_team_name(&away.team_name), away.team_abbr);
        away_participant.metadata = json!({ "nba_team_id": away.team_id });

        let overtime = home.stats.min.is_some_and(|m| m > OVERTIME_MIN_THRESHOLD)
            || away.stats.min.is_some_and(|m| m > OVERTIME_MIN_THRESHOLD);

        result.push(IngestedMatch {
            sport: "BASKETBALL",
            competition_code: "NBA".to_string(),
            competition_name: "NBA".to_string(),
            competition_country: Some("USA".to_string()),
            season: normalize_season_label(&home.season_year),
            match_date: home.match_date,
            status: "FINISHED".to_string(),
            home: home_participant,
            away: away_participant,
            home_score: Some(home.pts),
            away_score: Some(away.pts),
            winner: winner_from_scores(home.pts, away.pts, false).map(str::to_string),
            details: MatchDetails::Basketball {
                quarters: vec![],
                overtime,
                game_date: Some(home.game_date_str),
                is_neutral_site: Some(is_neutral),
                season_type: Some(season_type.to_string()),
                home_stats: Some(Box::new(home.stats)),
                away_stats: Some(Box::new(away.stats)),
            },
            external_ids: json!({ "nba_game_id": game_id }),
        });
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

/// Pobiera sezon NBA z `stats.nba.com/stats/teamgamelogs` (`Regular Season` i `Playoffs`, `Base` + `Advanced`).
pub async fn sync_nba_stats_season(state: &AppState, season_start: i32) -> AppResult<usize> {
    let season_short = short_season_label(season_start);
    let timeout = Duration::from_secs(state.config.nba_stats_timeout_secs.max(10));
    let delay = Duration::from_millis(state.config.nba_stats_delay_ms);
    let mut total = 0;

    for season_type in NBA_SEASON_TYPES {
        let base_url = nba_team_gamelogs_url(&season_short, season_type, "Base");
        let base_json = fetch_text_with_timeout(
            &state.nba_stats_client,
            &base_url,
            &NBA_STATS_HEADERS,
            timeout,
            &NBA_STATS_RETRY_DELAYS,
        )
        .await?;
        tokio::time::sleep(delay).await;

        let adv_url = nba_team_gamelogs_url(&season_short, season_type, "Advanced");
        let adv_json = fetch_text_with_timeout(
            &state.nba_stats_client,
            &adv_url,
            &NBA_STATS_HEADERS,
            timeout,
            &NBA_STATS_RETRY_DELAYS,
        )
        .await?;
        tokio::time::sleep(delay).await;

        let matches = parse_nba_team_gamelogs(&base_json, &adv_json, season_type)?;
        if matches.is_empty() {
            continue;
        }
        let count = store_matches(&state.db, &matches).await?;
        tracing::info!(
            season = %season_short,
            season_type,
            count,
            "NBA Stats: zapisano mecze"
        );
        total += count;
    }

    Ok(total)
}

// ---------------------------------------------------------------------------
// LeagueDashPlayerStats (`Advanced`, `PerGame`)
// ---------------------------------------------------------------------------

/// Parsuje odpowiedź `stats.nba.com/stats/leaguedashplayerstats` (`MeasureType=Advanced`, `PerMode=PerGame`)
/// do listy statystyk zawodników zgodnej z kolumnami `fetch_player_ratings()` z `prepare_data.py`.
pub fn parse_nba_player_stats(
    json: &str,
    season_short: &str,
) -> AppResult<Vec<IngestedNbaPlayerStats>> {
    let resp: NbaStatsResponse = serde_json::from_str(json)
        .map_err(|e| AppError::ExternalData(format!("NBA LeagueDashPlayerStats: {e}")))?;

    let set = resp.result_sets.first().ok_or_else(|| {
        AppError::ExternalData("NBA LeagueDashPlayerStats: brak resultSets".to_string())
    })?;
    if set.row_set.is_empty() {
        return Ok(Vec::new());
    }

    let idx = build_header_index(&set.headers);
    require_headers(
        &idx,
        &["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GP", "MIN"],
        "LeagueDashPlayerStats",
    )?;

    let season = normalize_season_label(season_short);
    let mut rows = Vec::with_capacity(set.row_set.len());

    for row in &set.row_set {
        let (Some(nba_player_id), Some(player_name), Some(team_abbr), Some(gp), Some(min)) = (
            row_i64(row, &idx, "PLAYER_ID"),
            row_str(row, &idx, "PLAYER_NAME"),
            row_str(row, &idx, "TEAM_ABBREVIATION"),
            row_i64(row, &idx, "GP").map(|v| v.max(0) as i32),
            row_f64(row, &idx, "MIN").map(|v| v.max(0.0)),
        ) else {
            continue;
        };

        rows.push(IngestedNbaPlayerStats {
            season: season.clone(),
            nba_player_id,
            player_name: player_name.to_string(),
            team_short_code: normalize_nba_team_code(team_abbr),
            gp,
            min,
            off_rating: row_f64(row, &idx, "OFF_RATING"),
            def_rating: row_f64(row, &idx, "DEF_RATING"),
            net_rating: row_f64(row, &idx, "NET_RATING"),
            pie: row_f64(row, &idx, "PIE"),
            usg_pct: row_f64(row, &idx, "USG_PCT"),
        });
    }

    Ok(rows)
}

/// Zapisuje (upsert) sezonowe statystyki zawodników NBA w jednej transakcji,
/// automatycznie wiążąc `team_participant_id` z tabelą `participants` po `short_code`.
pub async fn store_nba_player_stats(
    db: &PgPool,
    rows: &[IngestedNbaPlayerStats],
) -> AppResult<usize> {
    if rows.is_empty() {
        return Ok(0);
    }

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

    for p in rows {
        let team_participant_id = team_map.get(&p.team_short_code).copied();
        sqlx::query(
            r#"
            INSERT INTO nba_player_season_stats (
                season, nba_player_id, player_name, team_short_code, team_participant_id,
                gp, min, off_rating, def_rating, net_rating, pie, usg_pct, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, NOW())
            ON CONFLICT (season, nba_player_id) DO UPDATE SET
                player_name = EXCLUDED.player_name,
                team_short_code = EXCLUDED.team_short_code,
                team_participant_id = COALESCE(EXCLUDED.team_participant_id, nba_player_season_stats.team_participant_id),
                gp = EXCLUDED.gp,
                min = EXCLUDED.min,
                off_rating = EXCLUDED.off_rating,
                def_rating = EXCLUDED.def_rating,
                net_rating = EXCLUDED.net_rating,
                pie = EXCLUDED.pie,
                usg_pct = EXCLUDED.usg_pct,
                updated_at = NOW()
            "#,
        )
        .bind(&p.season)
        .bind(p.nba_player_id)
        .bind(&p.player_name)
        .bind(&p.team_short_code)
        .bind(team_participant_id)
        .bind(p.gp)
        .bind(p.min)
        .bind(p.off_rating)
        .bind(p.def_rating)
        .bind(p.net_rating)
        .bind(p.pie)
        .bind(p.usg_pct)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(rows.len())
}

/// Pobiera i zapisuje sezonowe statystyki zawodników NBA (`leaguedashplayerstats` Advanced PerGame).
pub async fn sync_nba_player_stats_season(state: &AppState, season_start: i32) -> AppResult<usize> {
    let season_short = short_season_label(season_start);
    let timeout = Duration::from_secs(state.config.nba_stats_timeout_secs.max(10));
    let delay = Duration::from_millis(state.config.nba_stats_delay_ms);

    let url = nba_player_stats_url(&season_short);
    let body = fetch_text_with_timeout(
        &state.nba_stats_client,
        &url,
        &NBA_STATS_HEADERS,
        timeout,
        &NBA_STATS_RETRY_DELAYS,
    )
    .await?;
    tokio::time::sleep(delay).await;

    let rows = parse_nba_player_stats(&body, &season_short)?;
    store_nba_player_stats(&state.db, &rows).await
}
