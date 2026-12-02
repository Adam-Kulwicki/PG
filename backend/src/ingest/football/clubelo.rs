// src/ingest/football/clubelo.rs
//! Klient i parser rankingów siły drużyn z `https://clubelo.com`.
//!
//! Dla ochrony przed *data leakage* historyczny rating każdego meczu pochodzi zawsze z dnia
//! poprzedzającego spotkanie (`Date <= match_date.date_naive() - 1 dzień`), a ze strony
//! `/Fixtures` pobierane są wyłącznie przedmeczowe prognozy dla spotkań `SCHEDULED`.

use std::{
    collections::{HashMap, HashSet},
    time::Duration,
};

use chrono::{DateTime, Duration as ChronoDuration, NaiveDate, Utc};
use serde::Deserialize;
use sqlx::types::Json;

use super::{
    clubelo_archive::{
        collect_live_calibration_samples, compute_league_calibration_offsets,
        fetch_sql_calibration_samples, load_or_fetch_clubelo_archive, ClubEloArchiveMap,
        CALIBRATION_MIN_SAMPLES,
    },
    teams::{clubelo_slug, league_spec, normalize_football_team_name, TOP5_LEAGUES},
};
use crate::{
    error::{AppError, AppResult},
    ingest::{fetch_text_with_timeout, merge_match_details},
    models::match_model::{FootballPreMatchElo, MatchDetails},
    state::AppState,
};

const CLUBELO_TIMEOUT: Duration = Duration::from_secs(20);
const CLUBELO_REQUEST_DELAY: Duration = Duration::from_millis(300);
const CLUBELO_RETRY_DELAYS: [Duration; 2] = [Duration::from_secs(2), Duration::from_secs(5)];

const CLUBELO_HEADERS: [(&str, &str); 2] = [
    (
        "User-Agent",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
    ),
    ("Accept", "text/html,application/xhtml+xml"),
];

/// Punkt na osi czasu Elo z wykresu na stronie `https://clubelo.com/{slug}`.
#[derive(Debug, Clone, PartialEq)]
pub struct ClubEloPoint {
    pub date: NaiveDate,
    pub elo: f64,
}

/// Nadchodzący mecz z prawdopodobieństwami wyliczonymi na `https://clubelo.com/Fixtures`.
#[derive(Debug, Clone, PartialEq)]
pub struct ClubEloFixture {
    pub date: NaiveDate,
    pub home: String,
    pub away: String,
    pub home_rank: Option<i32>,
    pub away_rank: Option<i32>,
    pub prob_home: f64,
    pub prob_draw: f64,
    pub prob_away: f64,
}

#[derive(Debug, Deserialize)]
struct VegaEloRow {
    #[serde(rename = "Date")]
    date: String,
    #[serde(rename = "Elo")]
    elo: f64,
}

#[derive(Debug, sqlx::FromRow)]
struct FootballMatchEloRow {
    id: i32,
    competition_code: String,
    match_date: DateTime<Utc>,
    status: String,
    match_details: Json<MatchDetails>,
    home_name: String,
    away_name: String,
}

/// Wyciąga historię ratingów Elo z osadzonego JSON-a Vega-Lite (`"datasets": { ...: [...] }`)
/// na stronie `https://clubelo.com/{ClubSlug}`.
///
/// Jeśli podstrona nieaktywnego klubu przekierowała `302 -> /` (HTML strony głównej z `const eloData`),
/// zwraca pusty wektor zamiast błędu parsowania, aby płynnie przejść do fallbacku z archiwum.
pub fn parse_clubelo_team_page_history(html: &str) -> AppResult<Vec<ClubEloPoint>> {
    if html.contains("const eloData = [") {
        return Ok(Vec::new());
    }

    let datasets_pos = html.find("\"datasets\"").ok_or_else(|| {
        AppError::ExternalData("ClubElo: brak sekcji datasets na stronie klubu".to_string())
    })?;
    let after_datasets = &html[datasets_pos..];

    // Pierwsza tablica `[...]` w `datasets` zawiera punkty `{Date, Elo, Golo, segment_id}`.
    let array_start = after_datasets
        .find('[')
        .ok_or_else(|| AppError::ExternalData("ClubElo: brak tablicy punktów Elo".to_string()))?;
    let slice = &after_datasets[array_start..];
    let array_end = slice
        .find(']')
        .ok_or_else(|| AppError::ExternalData("ClubElo: niedomknięta tablica Elo".to_string()))?;

    let rows: Vec<VegaEloRow> = serde_json::from_str(&slice[..=array_end])
        .map_err(|e| AppError::ExternalData(format!("ClubElo JSON: {e}")))?;

    let mut points: Vec<ClubEloPoint> = rows
        .into_iter()
        .filter(|r| r.elo.is_finite())
        .filter_map(|r| {
            let date = r
                .date
                .get(..10)
                .and_then(|d| NaiveDate::parse_from_str(d, "%Y-%m-%d").ok())?;
            Some(ClubEloPoint { date, elo: r.elo })
        })
        .collect();

    points.sort_by_key(|p| p.date);
    Ok(points)
}

/// Wyszukuje przedmeczowy rating Elo z dnia `<= match_date.date_naive() - 1 dzień` (`D - 1`).
pub fn lookup_pre_match_elo_point(
    points: &[ClubEloPoint],
    match_date: DateTime<Utc>,
) -> Option<f64> {
    let target_day = match_date.date_naive() - ChronoDuration::days(1);
    points
        .iter()
        .filter(|p| p.date <= target_day)
        .max_by_key(|p| p.date)
        .map(|p| p.elo)
}

/// Usuwa znaczniki HTML z krótkiego fragmentu i zwraca czysty tekst.
fn strip_html_tags(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len());
    let mut in_tag = false;
    for ch in raw.chars() {
        match ch {
            '<' => in_tag = true,
            '>' => in_tag = false,
            _ if !in_tag => out.push(ch),
            _ => {}
        }
    }
    out.trim().to_string()
}

/// Wyciąga pierwszy napis pomiędzy `prefix` i `suffix`.
fn extract_between<'a>(haystack: &'a str, prefix: &str, suffix: &str) -> Option<&'a str> {
    let start = haystack.find(prefix)? + prefix.len();
    let rest = &haystack[start..];
    let end = rest.find(suffix)?;
    Some(&rest[..end])
}

/// Normalizuje nazwę klubu na podstawie sluga URL (`href="/Slug"`) lub wyświetlanej nazwy.
fn resolve_club_name(slug: Option<&str>, display_name: &str) -> String {
    let cleaned_name = strip_html_tags(display_name);
    if !cleaned_name.is_empty() {
        let by_name = normalize_football_team_name(&cleaned_name);
        if by_name != cleaned_name.trim() {
            return by_name.to_string();
        }
    }
    if let Some(s) = slug.map(str::trim).filter(|s| !s.is_empty()) {
        let by_slug = normalize_football_team_name(s);
        if by_slug != s {
            return by_slug.to_string();
        }
    }
    if !cleaned_name.is_empty() {
        normalize_football_team_name(&cleaned_name).to_string()
    } else {
        slug.unwrap_or_default().trim().to_string()
    }
}

fn is_top5_clubelo_country(country: &str) -> bool {
    TOP5_LEAGUES
        .iter()
        .any(|spec| spec.clubelo_country.eq_ignore_ascii_case(country))
}

fn is_reserve_or_duplicate_clubelo_slug(slug: &str) -> bool {
    let lower = slug.to_ascii_lowercase();
    lower.starts_with("lsapi-") || lower.ends_with("-b") || lower.ends_with("-ii")
}

/// Parsuje tablicę JS `const eloData = [...]` (Top 50 klubów Europy) ze strony głównej ClubElo.
fn parse_clubelo_elodata_array(
    html: &str,
    rankings: &mut HashMap<String, (f64, Option<i32>)>,
    authoritative: &mut HashSet<String>,
) -> AppResult<bool> {
    let marker = "const eloData = [";
    let Some(start) = html.find(marker).map(|i| i + marker.len()) else {
        return Ok(false);
    };
    let rest = &html[start..];
    let end = rest.find("];").ok_or_else(|| {
        AppError::ExternalData("ClubElo: niedomknięta tablica eloData".to_string())
    })?;

    let mut cursor = &rest[..end];

    // Każdy wpis ma format: `['<td ...><small> 1 </small><a href="/Arsenal">Arsenal...</a></td>', '2045', ...]`
    while let Some(item_start) = cursor.find("['") {
        let after_start = &cursor[item_start + 2..];
        let Some(item_end) = after_start.find("']") else {
            break;
        };
        let row_slice = &after_start[..item_end];
        cursor = &after_start[item_end + 2..];

        let cols: Vec<&str> = row_slice.split("', '").collect();
        if cols.len() < 2 {
            continue;
        }
        let cell = cols[0];
        let Ok(elo) = cols[1].trim().parse::<f64>() else {
            continue;
        };
        if !elo.is_finite() {
            continue;
        }

        let rank =
            extract_between(cell, "<small>", "</small>").and_then(|r| r.trim().parse::<i32>().ok());
        let club_cell = cell
            .rfind("href=\"/")
            .map(|pos| &cell[pos..])
            .unwrap_or(cell);
        let slug = extract_between(club_cell, "href=\"/", "\"");
        let anchor_body = club_cell
            .find('>')
            .map(|gt| &club_cell[gt + 1..])
            .and_then(|s| s.split("</a>").next())
            .unwrap_or(club_cell);
        let canonical = resolve_club_name(slug, anchor_body);
        if !canonical.is_empty() {
            authoritative.insert(canonical.clone());
            rankings.insert(canonical, (elo, rank));
        }
    }

    Ok(true)
}

/// Parsuje pojedynczy wiersz z bocznej tabeli krajowej `<table class="ast">` na stronie głównej ClubElo.
fn parse_clubelo_country_table_row(
    row: &str,
    rankings: &mut HashMap<String, (f64, Option<i32>)>,
    authoritative: &mut HashSet<String>,
) {
    // Pierwszy link to flaga kraju (`/ENG`, `/ESP`, `/GER`, `/ITA`, `/FRA`).
    // Filtrujemy wyłącznie kraje Top 5, żeby uniknąć kolizji nazw z klubami spoza Europy
    // (np. `Barcelona` z Ekwadoru, `Liverpool` z Urugwaju czy `Everton` z Chile).
    let Some(country_href_pos) = row.find("href=\"/") else {
        return;
    };
    let after_country_prefix = &row[country_href_pos + 7..];
    let Some(country_end) = after_country_prefix.find('"') else {
        return;
    };
    let country = after_country_prefix[..country_end].trim();
    if !is_top5_clubelo_country(country) {
        return;
    }

    let after_country_link = &after_country_prefix[country_end + 1..];
    let Some(club_href_pos) = after_country_link.find("href=\"/") else {
        return;
    };
    let club_slice = &after_country_link[club_href_pos..];
    let Some(slug) = extract_between(club_slice, "href=\"/", "\"")
        .map(str::trim)
        .filter(|s| !s.is_empty())
    else {
        return;
    };

    let Some(elo_raw) = extract_between(row, "<td class=\"r\">", "</td>") else {
        return;
    };
    // Tymczasowe ratingi z sufiksem `p` (provisional) odrzucamy przez standardowe parsowanie `f64`.
    let Ok(elo) = elo_raw.trim().parse::<f64>() else {
        return;
    };
    if !elo.is_finite() {
        return;
    }

    let anchor_slice = club_slice
        .find("</a>")
        .map(|end| &club_slice[..end])
        .unwrap_or(club_slice);
    let display_name = extract_between(anchor_slice, "<span class=\"Ast\">", "</span>")
        .or_else(|| anchor_slice.find('>').map(|gt| &anchor_slice[gt + 1..]))
        .unwrap_or_default();

    let canonical = resolve_club_name(Some(slug), display_name);
    if canonical.is_empty() {
        return;
    }

    let rank =
        extract_between(row, "<small>", "</small>").and_then(|r| r.trim().parse::<i32>().ok());
    let is_exact_slug =
        clubelo_slug(&canonical).is_some_and(|expected| expected.eq_ignore_ascii_case(slug));

    if is_exact_slug {
        if authoritative.insert(canonical.clone()) {
            rankings.insert(canonical, (elo, rank));
        }
        return;
    }

    // Rezerwy (`-b`, `-ii`) oraz duplikaty `lsapi-*` z niższych lig nie mogą nadpisywać pierwszej drużyny.
    if authoritative.contains(&canonical) || is_reserve_or_duplicate_clubelo_slug(slug) {
        return;
    }

    rankings.entry(canonical).or_insert((elo, rank));
}

/// Parsuje boczne tabele krajowe `<table class="ast">` (wszystkie aktywne kluby Top 5 krajów, także poza Top 50).
/// Sekcja `<i>Lower</i>` jest pomijana, ponieważ podstrony tych klubów na `clubelo.com` przekierowują `302 -> /`.
fn parse_clubelo_country_tables(
    html: &str,
    rankings: &mut HashMap<String, (f64, Option<i32>)>,
    authoritative: &mut HashSet<String>,
) -> bool {
    let table_marker = "<table class=\"ast\">";
    let mut rest = html;
    let mut found_any_table = false;

    while let Some(table_start) = rest.find(table_marker) {
        found_any_table = true;
        let after_open = &rest[table_start + table_marker.len()..];
        let Some(table_end) = after_open.find("</table>") else {
            break;
        };
        let mut table_cursor = &after_open[..table_end];
        rest = &after_open[table_end + 8..];

        let mut in_lower_section = false;
        while let Some(tr_start) = table_cursor.find("<tr") {
            let after_tr = &table_cursor[tr_start + 3..];
            let Some(tr_open_end) = after_tr.find('>') else {
                break;
            };
            let after_tr_open = &after_tr[tr_open_end + 1..];
            let Some(tr_end) = after_tr_open.find("</tr>") else {
                break;
            };
            let row = &after_tr_open[..tr_end];
            table_cursor = &after_tr_open[tr_end + 5..];

            if !row.contains("href=\"/") {
                if let Some(section_label) = extract_between(row, "<i>", "</i>").map(str::trim) {
                    if section_label.eq_ignore_ascii_case("lower") {
                        in_lower_section = true;
                    } else if section_label
                        .get(..5)
                        .is_some_and(|prefix| prefix.eq_ignore_ascii_case("level"))
                    {
                        in_lower_section = false;
                    }
                }
                continue;
            }
            if in_lower_section {
                continue;
            }

            parse_clubelo_country_table_row(row, rankings, authoritative);
        }
    }

    found_any_table
}

/// Parsuje bieżący ranking klubów ze strony głównej `https://clubelo.com/`:
/// łączy tablicę `const eloData = [...]` (Top 50 Europy) z tabelami krajowymi `<table class="ast">`
/// dla krajów Top 5 (`ENG`, `ESP`, `GER`, `ITA`, `FRA`), aby pokryć także drużyny spoza Top 50.
pub fn parse_clubelo_home_rankings(html: &str) -> AppResult<HashMap<String, (f64, Option<i32>)>> {
    let mut rankings = HashMap::new();
    let mut authoritative = HashSet::new();

    let has_elodata = parse_clubelo_elodata_array(html, &mut rankings, &mut authoritative)?;
    let has_country_tables = parse_clubelo_country_tables(html, &mut rankings, &mut authoritative);

    if !has_elodata && !has_country_tables {
        return Err(AppError::ExternalData(
            "ClubElo: brak tablicy eloData oraz tabel krajowych".to_string(),
        ));
    }

    Ok(rankings)
}

/// Wyciąga nazwę klubu, ranking oraz pierwszą niepustą wartość procentową z wiersza tabeli `/Fixtures`.
fn parse_fixture_side(row_html: &str) -> Option<(String, Option<i32>, f64)> {
    let rank =
        extract_between(row_html, "<small>", "</small>").and_then(|r| r.trim().parse::<i32>().ok());

    let anchor_pos = row_html.find("href=\"/")?;
    let after_href = &row_html[anchor_pos + 7..];
    // Pomijamy pierwszy link flagi kraju (`/ENG`, `/FRA`), szukając linku samego klubu po nim.
    let club_href_start = after_href
        .find("href=\"/")
        .map(|offset| anchor_pos + 7 + offset)
        .unwrap_or(anchor_pos);
    let club_slice = &row_html[club_href_start..];
    let slug = extract_between(club_slice, "href=\"/", "\"");
    let display_name = extract_between(club_slice, "<span class=\"min641\">", "</span>")
        .or_else(|| extract_between(club_slice, ">", "</a>"))
        .unwrap_or_default();
    let club = resolve_club_name(slug, display_name);
    if club.is_empty() {
        return None;
    }

    let after_club_link = club_slice
        .find("</a>")
        .map(|i| &club_slice[i + 4..])
        .unwrap_or(club_slice);
    let prob = first_non_empty_percent(after_club_link)?;
    Some((club, rank, prob))
}

fn first_non_empty_percent(mut slice: &str) -> Option<f64> {
    let marker = "<span class=\"min1081\">";
    while let Some(pos) = slice.find(marker) {
        let rest = &slice[pos + marker.len()..];
        let Some(end) = rest.find("</span>") else {
            break;
        };
        let raw = rest[..end].trim().trim_end_matches('%');
        if let Ok(pct) = raw.parse::<f64>() {
            if pct.is_finite() {
                return Some(pct / 100.0);
            }
        }
        slice = &rest[end + 7..];
    }
    None
}

/// Parsuje prawdopodobieństwa nadchodzących meczów ze strony `https://clubelo.com/Fixtures`.
pub fn parse_clubelo_fixtures_html(html: &str) -> AppResult<Vec<ClubEloFixture>> {
    let mut fixtures = Vec::new();
    let marker = "data-utc-time='";
    let mut rest = html;

    while let Some(pos) = rest.find(marker) {
        let after_marker = &rest[pos + marker.len()..];
        let Some(date_raw) = after_marker.get(..10) else {
            break;
        };
        let Ok(date) = NaiveDate::parse_from_str(date_raw, "%Y-%m-%d") else {
            rest = after_marker;
            continue;
        };

        let Some(home_end) = after_marker.find("</tr>") else {
            break;
        };
        let home_row = &after_marker[..home_end];
        let after_home = &after_marker[home_end + 5..];
        let Some(away_end) = after_home.find("</tr>") else {
            break;
        };
        let away_row = &after_home[..away_end];
        rest = &after_home[away_end + 5..];

        let Some((home, home_rank, prob_home)) = parse_fixture_side(home_row) else {
            continue;
        };
        let Some((away, away_rank, prob_away)) = parse_fixture_side(away_row) else {
            continue;
        };
        let Some(draw_cell_pos) = home_row.find("rowspan=\"2\"") else {
            continue;
        };
        let Some(prob_draw) = first_non_empty_percent(&home_row[draw_cell_pos..]) else {
            continue;
        };

        fixtures.push(ClubEloFixture {
            date,
            home,
            away,
            home_rank,
            away_rank,
            prob_home,
            prob_draw,
            prob_away,
        });
    }

    Ok(fixtures)
}

/// Składa strukturę [`FootballPreMatchElo`] z opcjonalnych ratingów drużyn oraz prognoz `/Fixtures`.
pub fn build_pre_match_elo(
    home: Option<(f64, Option<i32>)>,
    away: Option<(f64, Option<i32>)>,
    fixture: Option<&ClubEloFixture>,
) -> Option<FootballPreMatchElo> {
    if home.is_none() && away.is_none() && fixture.is_none() {
        return None;
    }

    let home_elo = home.map(|(e, _)| e);
    let away_elo = away.map(|(e, _)| e);
    let elo_diff = home_elo.zip(away_elo).map(|(h, a)| h - a);
    let home_rank = home
        .and_then(|(_, r)| r)
        .or_else(|| fixture.and_then(|f| f.home_rank));
    let away_rank = away
        .and_then(|(_, r)| r)
        .or_else(|| fixture.and_then(|f| f.away_rank));

    let probs = fixture.filter(|f| f.prob_home + f.prob_draw + f.prob_away > 0.5);

    Some(FootballPreMatchElo {
        home_elo,
        away_elo,
        elo_diff,
        home_rank,
        away_rank,
        clubelo_prob_home: probs.map(|f| f.prob_home),
        clubelo_prob_draw: probs.map(|f| f.prob_draw),
        clubelo_prob_away: probs.map(|f| f.prob_away),
    })
}

async fn fetch_clubelo_html(client: &reqwest::Client, path: &str) -> AppResult<String> {
    let url = format!("https://clubelo.com/{path}");
    fetch_text_with_timeout(
        client,
        &url,
        &CLUBELO_HEADERS,
        CLUBELO_TIMEOUT,
        &CLUBELO_RETRY_DELAYS,
    )
    .await
}

fn existing_pre_match_elo(details: &MatchDetails) -> Option<&FootballPreMatchElo> {
    match details {
        MatchDetails::Football { pre_match_elo, .. } => pre_match_elo.as_deref(),
        _ => None,
    }
}

/// Czy warto odpytywać stronę `clubelo.com/{slug}` dla wskazanego klubu.
///
/// Gdy bieżący ranking ze strony głównej (`current_rankings`) został pobrany i nie zawiera klubu
/// (np. drużyna spadła poza ligi śledzone na bieżąco), podstrona `clubelo.com/{slug}` zwraca
/// przekierowanie `302 -> /`. Pomijamy wtedy zbędny request i oddajemy obsługę do archiwum `EloRatings.csv`.
pub fn should_fetch_clubelo_team_page(
    canonical_name: &str,
    current_rankings: &HashMap<String, (f64, Option<i32>)>,
) -> bool {
    current_rankings.is_empty() || current_rankings.contains_key(canonical_name)
}

/// Wyznacza przedmeczowy rating Elo drużyny dla meczu historycznego (`D - 1`):
/// najpierw z wykresu live `clubelo.com/{slug}` (wraz z bieżącym rankingiem), a w razie
/// braku pokrycia z skalibrowanego archiwum `EloRatings.csv` (z `rank = None`, bez wycieku rankingu).
pub fn resolve_historical_team_elo(
    canonical_name: &str,
    country_code: Option<&str>,
    match_date: DateTime<Utc>,
    club_histories: &HashMap<String, Vec<ClubEloPoint>>,
    current_rankings: &HashMap<String, (f64, Option<i32>)>,
    archive: Option<(&ClubEloArchiveMap, &HashMap<String, f64>)>,
) -> Option<(f64, Option<i32>)> {
    if let Some(elo) = club_histories
        .get(canonical_name)
        .and_then(|points| lookup_pre_match_elo_point(points, match_date))
    {
        let rank = current_rankings.get(canonical_name).and_then(|(_, r)| *r);
        return Some((elo, rank));
    }

    let (archive_map, offsets) = archive?;
    let country = country_code?;
    let points = archive_map.get(&(country.to_string(), canonical_name.to_string()))?;
    let raw_elo = lookup_pre_match_elo_point(points, match_date)?;
    let offset = offsets.get(country).copied().unwrap_or(0.0);
    Some((raw_elo + offset, None))
}

fn collect_missing_archive_countries(
    rows: &[FootballMatchEloRow],
    club_histories: &HashMap<String, Vec<ClubEloPoint>>,
) -> HashSet<&'static str> {
    let mut needed_countries = HashSet::new();

    for row in rows {
        if row.status == "SCHEDULED" {
            continue;
        }
        let Some(spec) = league_spec(&row.competition_code) else {
            continue;
        };

        let existing = existing_pre_match_elo(&row.match_details.0);
        let side_pairs = [
            (&row.home_name, existing.and_then(|e| e.home_elo)),
            (&row.away_name, existing.and_then(|e| e.away_elo)),
        ];

        for (team_name, existing_side) in side_pairs {
            if existing_side.is_some() {
                continue;
            }
            let canonical = normalize_football_team_name(team_name);
            let has_live_elo = club_histories
                .get(canonical)
                .and_then(|points| lookup_pre_match_elo_point(points, row.match_date))
                .is_some();
            if !has_live_elo {
                needed_countries.insert(spec.clubelo_country);
                break;
            }
        }
    }

    needed_countries
}

/// Wzbogaca istniejące mecze piłkarskie w bazie o przedmeczowe ratingi z `https://clubelo.com` (`D - 1`)
/// oraz prawdopodobieństwa `/Fixtures` dla spotkań `SCHEDULED`. Nigdy nie tworzy nowych meczów.
pub async fn enrich_matches_with_clubelo(
    state: &AppState,
    league_codes: &[&str],
) -> AppResult<usize> {
    if league_codes.is_empty() {
        return Ok(0);
    }

    let codes: Vec<String> = league_codes.iter().map(|c| (*c).to_string()).collect();
    let rows: Vec<FootballMatchEloRow> = sqlx::query_as(
        r#"
        SELECT
            m.id,
            c.external_code AS competition_code,
            m.match_date,
            m.status,
            m.match_details,
            home.name AS home_name,
            away.name AS away_name
        FROM matches m
        JOIN competitions c ON c.id = m.competition_id
        JOIN participants home ON home.id = m.home_participant_id
        JOIN participants away ON away.id = m.away_participant_id
        WHERE c.sport = 'FOOTBALL'
          AND c.external_code = ANY($1)
          AND (
              m.match_details->'pre_match_elo' IS NULL
              OR m.match_details->'pre_match_elo'->>'home_elo' IS NULL
              OR m.match_details->'pre_match_elo'->>'away_elo' IS NULL
              OR m.status = 'SCHEDULED'
          )
        ORDER BY m.match_date ASC
        "#,
    )
    .bind(&codes)
    .fetch_all(&state.db)
    .await?;

    if rows.is_empty() {
        return Ok(0);
    }

    // 1. Aktualny ranking klubów (używany dla `SCHEDULED` oraz jako źródło `rank` w historii).
    let current_rankings: HashMap<String, (f64, Option<i32>)> =
        match fetch_clubelo_html(&state.http_client, "").await {
            Ok(html) => parse_clubelo_home_rankings(&html).unwrap_or_else(|err| {
                tracing::warn!("ClubElo home: błąd parsowania rankingu: {err}");
                HashMap::new()
            }),
            Err(err) => {
                tracing::warn!("ClubElo home: zapytanie nieudane: {err}");
                HashMap::new()
            }
        };

    // 2. Prognozy `/Fixtures` pobieramy tylko wtedy, gdy mamy mecze `SCHEDULED`.
    let has_scheduled = rows.iter().any(|r| r.status == "SCHEDULED");
    let fixtures: Vec<ClubEloFixture> = if has_scheduled {
        match fetch_clubelo_html(&state.http_client, "Fixtures").await {
            Ok(html) => parse_clubelo_fixtures_html(&html).unwrap_or_else(|err| {
                tracing::warn!("ClubElo Fixtures: błąd parsowania: {err}");
                Vec::new()
            }),
            Err(err) => {
                tracing::warn!("ClubElo Fixtures: zapytanie nieudane: {err}");
                Vec::new()
            }
        }
    } else {
        Vec::new()
    };

    // 3. Dla meczów historycznych pobieramy raz na klub wykres historii z `clubelo.com/{slug}`.
    let mut club_histories: HashMap<String, Vec<ClubEloPoint>> = HashMap::new();
    let mut fetched_any_club = false;
    for row in &rows {
        if row.status == "SCHEDULED" {
            continue;
        }
        for team_name in [&row.home_name, &row.away_name] {
            let canonical = normalize_football_team_name(team_name).to_string();
            if club_histories.contains_key(&canonical) {
                continue;
            }
            let Some(slug) = clubelo_slug(&canonical) else {
                club_histories.insert(canonical, Vec::new());
                continue;
            };
            if !should_fetch_clubelo_team_page(&canonical, &current_rankings) {
                tracing::debug!(
                    team = %canonical,
                    club = slug,
                    "ClubElo: klub nieobecny w bieżącym rankingu live – pomijam zapytanie o stronę klubu (fallback do archiwum)"
                );
                club_histories.insert(canonical, Vec::new());
                continue;
            }
            if fetched_any_club {
                tokio::time::sleep(CLUBELO_REQUEST_DELAY).await;
            }
            fetched_any_club = true;

            let points = match fetch_clubelo_html(&state.http_client, slug).await {
                Ok(html) => parse_clubelo_team_page_history(&html).unwrap_or_else(|err| {
                    tracing::warn!(club = slug, "ClubElo: błąd parsowania strony klubu: {err}");
                    Vec::new()
                }),
                Err(err) => {
                    tracing::warn!(club = slug, "ClubElo: błąd pobierania historii: {err}");
                    Vec::new()
                }
            };
            club_histories.insert(canonical, points);
        }
    }

    // Leniwe ładowanie archiwum `EloRatings.csv` tylko wtedy, gdy zostały mecze historyczne z brakującym Elo.
    let needed_archive_countries = collect_missing_archive_countries(&rows, &club_histories);
    let archive_data: Option<(ClubEloArchiveMap, HashMap<String, f64>)> =
        if needed_archive_countries.is_empty() {
            None
        } else {
            match load_or_fetch_clubelo_archive(&state.http_client).await {
                Ok(archive_map) => {
                    let live_samples =
                        collect_live_calibration_samples(&club_histories, &archive_map);
                    let mut fallback_samples: HashMap<String, Vec<f64>> = HashMap::new();

                    for spec in TOP5_LEAGUES {
                        let country_code = spec.clubelo_country;
                        if !needed_archive_countries.contains(country_code) {
                            continue;
                        }
                        let live_count = live_samples.get(country_code).map_or(0, Vec::len);
                        if live_count < CALIBRATION_MIN_SAMPLES {
                            let sql_samples =
                                fetch_sql_calibration_samples(&state.db, &spec, &archive_map)
                                    .await?;
                            fallback_samples.insert(country_code.to_string(), sql_samples);
                        }
                    }

                    let offsets = compute_league_calibration_offsets(
                        &club_histories,
                        &archive_map,
                        &fallback_samples,
                    );
                    Some((archive_map, offsets))
                }
                Err(err) => {
                    tracing::warn!(
                        "ClubElo archiwum: nie udało się wczytać/pobrać EloRatings.csv: {err}"
                    );
                    None
                }
            }
        };
    let archive_ref = archive_data
        .as_ref()
        .map(|(archive_map, offsets)| (archive_map, offsets));

    // 4. Dopinamy wyliczone Elo do `match_details` w jednej transakcji SQL.
    let mut tx = state.db.begin().await?;
    let mut updated = 0;
    let mut warned_unresolved_teams: HashSet<(String, String)> = HashSet::new();

    for row in rows {
        let home_canonical = normalize_football_team_name(&row.home_name);
        let away_canonical = normalize_football_team_name(&row.away_name);

        let (home_elo, away_elo) = if row.status == "SCHEDULED" {
            (
                current_rankings.get(home_canonical).copied(),
                current_rankings.get(away_canonical).copied(),
            )
        } else {
            let country_code = league_spec(&row.competition_code).map(|spec| spec.clubelo_country);
            let existing = existing_pre_match_elo(&row.match_details.0);
            let existing_home = existing.and_then(|e| e.home_elo);
            let existing_away = existing.and_then(|e| e.away_elo);

            let mut resolve_side = |canonical: &str, existing_side: Option<f64>| {
                // Istniejącej wartości z bazy (live) nie nadpisujemy archiwum przy przejściowym błędzie sieci.
                let side_archive = if existing_side.is_some() {
                    None
                } else {
                    archive_ref
                };
                let resolved = resolve_historical_team_elo(
                    canonical,
                    country_code,
                    row.match_date,
                    &club_histories,
                    &current_rankings,
                    side_archive,
                );
                if existing_side.is_none()
                    && resolved.is_none()
                    && warned_unresolved_teams
                        .insert((row.competition_code.clone(), canonical.to_string()))
                {
                    tracing::warn!(
                        league = %row.competition_code,
                        team = canonical,
                        match_date = %row.match_date,
                        "ClubElo: brak ratingu Elo zarówno w historii live, jak i w archiwum"
                    );
                }
                resolved
            };

            (
                resolve_side(home_canonical, existing_home),
                resolve_side(away_canonical, existing_away),
            )
        };

        let fixture = if row.status == "SCHEDULED" {
            let match_day = row.match_date.date_naive();
            fixtures.iter().find(|f| {
                f.home == home_canonical
                    && f.away == away_canonical
                    && (f.date - match_day).num_days().abs() <= 1
            })
        } else {
            None
        };

        let Some(new_elo) = build_pre_match_elo(home_elo, away_elo, fixture) else {
            continue;
        };

        let incoming_details = MatchDetails::Football {
            ht_home: None,
            ht_away: None,
            round: String::new(),
            home_stats: None,
            away_stats: None,
            pre_match_elo: Some(Box::new(new_elo)),
        };
        let merged_details = merge_match_details(row.match_details.0.clone(), incoming_details);
        if merged_details == row.match_details.0 {
            continue;
        }

        sqlx::query(
            r#"
            UPDATE matches
            SET match_details = $1,
                updated_at = NOW()
            WHERE id = $2
            "#,
        )
        .bind(Json(&merged_details))
        .bind(row.id)
        .execute(&mut *tx)
        .await?;

        updated += 1;
    }

    tx.commit().await?;
    Ok(updated)
}
