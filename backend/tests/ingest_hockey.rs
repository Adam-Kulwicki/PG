// tests/ingest_hockey.rs
use backend::{
    config::{parse_start_year, resolve_history_years},
    ingest::{
        hockey::{
            build_nhl_schedule_url, build_nhl_season_code, find_nhl_team_name_by_code,
            format_nhl_season, map_nhl_status, normalize_nhl_outcome_type, normalize_nhl_team_code,
            normalize_nhl_team_name, parse_nhl_schedule_page, resolve_nhl_season_date_bounds,
            resolve_nhl_season_type, resolve_nhl_team_name, NHL_GAME_TYPE_PLAYOFFS,
            NHL_GAME_TYPE_REGULAR,
        },
        merge_existing_match, merge_match_details, ExistingMatchRow, IngestedMatch,
        IngestedParticipant,
    },
    models::match_model::MatchDetails,
};
use chrono::{DateTime, NaiveDate, Utc};
use serde_json::{json, Value};
use sqlx::types::Json;

fn parse_utc(raw: &str) -> DateTime<Utc> {
    DateTime::parse_from_rfc3339(raw)
        .unwrap()
        .with_timezone(&Utc)
}

fn build_sample_hockey_match(
    status: &str,
    scores: Option<(i32, i32)>,
    details: MatchDetails,
    external_ids: Value,
) -> IngestedMatch {
    let winner = scores.map(|(home, away)| if home > away { "HOME" } else { "AWAY" }.to_string());
    IngestedMatch {
        sport: "HOCKEY",
        competition_code: "NHL".to_string(),
        competition_name: "NHL".to_string(),
        competition_country: Some("North America".to_string()),
        season: "2024-2025".to_string(),
        match_date: parse_utc("2024-10-09T02:00:00Z"),
        status: status.to_string(),
        home: IngestedParticipant::new("Seattle Kraken", Some("SEA".to_string())),
        away: IngestedParticipant::new("St. Louis Blues", Some("STL".to_string())),
        home_score: scores.map(|(home, _)| home),
        away_score: scores.map(|(_, away)| away),
        winner,
        details,
        external_ids,
    }
}

#[test]
fn parse_nhl_schedule_page_parses_fixture_and_filters_preseason_and_tbd() {
    let json_body = include_str!("fixtures/nhl_schedule_sample.json");
    let page = parse_nhl_schedule_page(json_body, Some(20242025)).unwrap();

    assert_eq!(
        page.next_start_date,
        Some(NaiveDate::from_ymd_opt(2024, 10, 15).unwrap())
    );
    assert!(page.has_expected_season);
    assert!(!page.has_newer_season);
    // Z 9 meczów w fixture odpadają Preseason (2024010099) oraz TBD (2024030401).
    assert_eq!(page.matches.len(), 7);

    // 1. Zakończony mecz REG (OFF): data UTC z następnej doby, game_date lokalne 2024-10-08.
    let reg_game = &page.matches[0];
    assert_eq!(reg_game.sport, "HOCKEY");
    assert_eq!(reg_game.competition_code, "NHL");
    assert_eq!(reg_game.season, "2024-2025");
    assert_eq!(reg_game.status, "FINISHED");
    assert_eq!(reg_game.match_date, parse_utc("2024-10-09T02:00:00Z"));
    assert_eq!(reg_game.home.name, "Seattle Kraken");
    assert_eq!(reg_game.home.short_code.as_deref(), Some("SEA"));
    assert_eq!(reg_game.home.metadata["nhl_team_id"], 55);
    assert_eq!(reg_game.away.name, "St. Louis Blues");
    assert_eq!(reg_game.away.short_code.as_deref(), Some("STL"));
    assert_eq!(
        (reg_game.home_score, reg_game.away_score),
        (Some(2), Some(3))
    );
    assert_eq!(reg_game.winner.as_deref(), Some("AWAY"));
    assert_eq!(reg_game.external_ids["nhl_game_id"], json!(2024020001_i64));
    assert!(reg_game.external_ids["nhl_game_id"].is_i64());
    assert_eq!(
        reg_game.details,
        MatchDetails::Hockey {
            outcome_type: Some("REG".to_string()),
            game_date: Some("2024-10-08".to_string()),
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: Some(false),
        }
    );

    // 2. Zakończony mecz OT na terenie neutralnym (FINAL + neutralSite: true).
    let ot_game = &page.matches[1];
    assert_eq!(ot_game.status, "FINISHED");
    assert_eq!((ot_game.home_score, ot_game.away_score), (Some(4), Some(3)));
    assert_eq!(ot_game.winner.as_deref(), Some("HOME"));
    assert_eq!(
        ot_game.details,
        MatchDetails::Hockey {
            outcome_type: Some("OT".to_string()),
            game_date: Some("2024-10-08".to_string()),
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: Some(true),
        }
    );

    // 3. Zakończony mecz SO bez pola `gameOutcome` — fallback na `periodDescriptor.periodType`.
    let so_game = &page.matches[2];
    assert_eq!(so_game.home.name, "New York Rangers");
    assert_eq!(so_game.away.name, "Montreal Canadiens");
    assert_eq!((so_game.home_score, so_game.away_score), (Some(3), Some(2)));
    assert_eq!(so_game.winner.as_deref(), Some("HOME"));
    assert_eq!(
        so_game.details,
        MatchDetails::Hockey {
            outcome_type: Some("SO".to_string()),
            game_date: Some("2024-10-08".to_string()),
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: Some(false),
        }
    );

    // 4. Nadchodzący mecz SCHEDULED: Utah Hockey Club znormalizowane do Utah Mammoth.
    let scheduled_game = &page.matches[3];
    assert_eq!(scheduled_game.status, "SCHEDULED");
    assert_eq!(scheduled_game.home.name, "Utah Mammoth");
    assert_eq!(scheduled_game.home.short_code.as_deref(), Some("UTA"));
    assert_eq!(scheduled_game.away.name, "Chicago Blackhawks");
    assert_eq!(
        (scheduled_game.home_score, scheduled_game.away_score),
        (None, None)
    );
    assert_eq!(scheduled_game.winner, None);
    assert_eq!(
        scheduled_game.details,
        MatchDetails::Hockey {
            outcome_type: None,
            game_date: Some("2024-10-09".to_string()),
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: Some(false),
        }
    );

    // 5. Mecz LIVE: wynik częściowy i zwycięzca nie mogą zostać zapisane przed końcem spotkania.
    let live_game = &page.matches[4];
    assert_eq!(live_game.status, "LIVE");
    assert_eq!((live_game.home_score, live_game.away_score), (None, None));
    assert_eq!(live_game.winner, None);
    assert!(matches!(
        live_game.details,
        MatchDetails::Hockey {
            outcome_type: None,
            ..
        }
    ));

    // 6. Mecz przełożony (`gameScheduleState: "PPD"`).
    let postponed_game = &page.matches[5];
    assert_eq!(postponed_game.status, "POSTPONED");
    assert_eq!(
        (postponed_game.home_score, postponed_game.away_score),
        (None, None)
    );

    // 7. Mecz fazy Playoffs (`gameType: 3`).
    let playoff_game = &page.matches[6];
    assert_eq!(playoff_game.status, "FINISHED");
    assert_eq!(
        playoff_game.details,
        MatchDetails::Hockey {
            outcome_type: Some("REG".to_string()),
            game_date: Some("2024-10-09".to_string()),
            season_type: Some("Playoffs".to_string()),
            is_neutral_site: Some(false),
        }
    );
}

#[test]
fn parse_nhl_schedule_page_filters_season_and_detects_newer_season() {
    let payload = json!({
        "nextStartDate": "2025-09-29",
        "gameWeek": [
            {
                "date": "2025-09-22",
                "games": [
                    {
                        "id": 2025010001,
                        "season": 20252026,
                        "gameType": 1,
                        "startTimeUTC": "2025-09-22T23:00:00Z",
                        "gameState": "FUT",
                        "awayTeam": { "id": 10, "abbrev": "TOR" },
                        "homeTeam": { "id": 8, "abbrev": "MTL" }
                    }
                ]
            }
        ]
    })
    .to_string();

    let page = parse_nhl_schedule_page(&payload, Some(20242025)).unwrap();
    assert!(page.matches.is_empty());
    assert!(!page.has_expected_season);
    assert!(page.has_newer_season);
}

#[test]
fn team_normalization_keeps_arizona_separate_from_utah_and_unifies_aliases() {
    assert_eq!(find_nhl_team_name_by_code("ARI"), Some("Arizona Coyotes"));
    assert_eq!(find_nhl_team_name_by_code("UTA"), Some("Utah Mammoth"));
    assert_eq!(
        resolve_nhl_team_name("UTA", Some("Utah"), Some("Utah Hockey Club")).as_deref(),
        Some("Utah Mammoth")
    );
    assert_eq!(
        resolve_nhl_team_name("ARI", Some("Arizona"), Some("Coyotes")).as_deref(),
        Some("Arizona Coyotes")
    );
    assert_eq!(
        resolve_nhl_team_name("NYR", Some("New York"), None).as_deref(),
        Some("New York Rangers")
    );
    assert_eq!(
        resolve_nhl_team_name("NYI", Some("New York"), None).as_deref(),
        Some("New York Islanders")
    );
    assert_eq!(normalize_nhl_team_code("utah"), "UTA");
    assert_eq!(normalize_nhl_team_code("la"), "LAK");
    assert_eq!(normalize_nhl_team_code("was"), "WSH");
    assert_eq!(normalize_nhl_team_name("Utah Hockey Club"), "Utah Mammoth");
    assert_eq!(
        normalize_nhl_team_name("Montréal Canadiens"),
        "Montreal Canadiens"
    );
    // Nieznany kod drużyny korzysta z fallbacku `placeName` + `commonName`.
    assert_eq!(
        resolve_nhl_team_name("QUE", Some("Quebec"), Some("Nordiques")).as_deref(),
        Some("Quebec Nordiques")
    );
}

#[test]
fn nhl_helpers_format_urls_seasons_statuses_and_outcomes() {
    let date = NaiveDate::from_ymd_opt(2024, 10, 8).unwrap();
    assert_eq!(
        build_nhl_schedule_url(date),
        "https://api-web.nhle.com/v1/schedule/2024-10-08"
    );
    assert_eq!(build_nhl_season_code(2024), 20242025);
    assert_eq!(format_nhl_season(20242025).as_deref(), Some("2024-2025"));
    assert_eq!(format_nhl_season(20242026), None);
    assert_eq!(format_nhl_season(18001801), None);

    assert_eq!(
        resolve_nhl_season_type(NHL_GAME_TYPE_REGULAR),
        Some("Regular Season")
    );
    assert_eq!(
        resolve_nhl_season_type(NHL_GAME_TYPE_PLAYOFFS),
        Some("Playoffs")
    );
    assert_eq!(resolve_nhl_season_type(1), None);
    assert_eq!(resolve_nhl_season_type(4), None);

    assert_eq!(map_nhl_status("OFF", Some("OK")), "FINISHED");
    assert_eq!(map_nhl_status("FINAL", None), "FINISHED");
    assert_eq!(map_nhl_status("CRIT", None), "LIVE");
    assert_eq!(map_nhl_status("PRE", None), "SCHEDULED");
    assert_eq!(map_nhl_status("FUT", Some("PPD")), "POSTPONED");
    assert_eq!(map_nhl_status("FUT", Some("CNCL")), "CANCELLED");

    assert_eq!(normalize_nhl_outcome_type("reg"), Some("REG"));
    assert_eq!(normalize_nhl_outcome_type("OT"), Some("OT"));
    assert_eq!(normalize_nhl_outcome_type("SO"), Some("SO"));
    assert_eq!(normalize_nhl_outcome_type("UNKNOWN"), None);

    let (start_date, end_date) = resolve_nhl_season_date_bounds(2019).unwrap();
    assert_eq!(start_date, NaiveDate::from_ymd_opt(2019, 9, 25).unwrap());
    assert_eq!(end_date, NaiveDate::from_ymd_opt(2020, 10, 1).unwrap());

    assert_eq!(parse_start_year("2018"), Some(2018));
    assert_eq!(parse_start_year("2018-19"), Some(2018));
    assert_eq!(
        resolve_history_years(Some(2022), 2025),
        vec![2022, 2023, 2024]
    );
    assert_eq!(resolve_history_years(None, 2025), vec![2023, 2024]);
}

#[test]
fn merge_hockey_details_and_existing_match_preserves_finished_state() {
    let merged_details = merge_match_details(
        MatchDetails::Hockey {
            outcome_type: Some("OT".to_string()),
            game_date: Some("2024-10-08".to_string()),
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: Some(true),
        },
        MatchDetails::Hockey {
            outcome_type: None,
            game_date: None,
            season_type: None,
            is_neutral_site: Some(false),
        },
    );
    assert_eq!(
        merged_details,
        MatchDetails::Hockey {
            outcome_type: Some("OT".to_string()),
            game_date: Some("2024-10-08".to_string()),
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: Some(true),
        }
    );

    let existing = ExistingMatchRow {
        id: 42,
        match_date: parse_utc("2024-10-09T02:00:00Z"),
        status: "FINISHED".to_string(),
        home_participant_id: 10,
        away_participant_id: 20,
        home_score: Some(2),
        away_score: Some(3),
        winner: Some("AWAY".to_string()),
        match_details: Json(MatchDetails::Hockey {
            outcome_type: Some("REG".to_string()),
            game_date: None,
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: None,
        }),
        external_ids: Json(json!({ "nhl_game_id": 2024020001_i64 })),
    };

    let incoming = build_sample_hockey_match(
        "SCHEDULED",
        None,
        MatchDetails::Hockey {
            outcome_type: None,
            game_date: Some("2024-10-08".to_string()),
            season_type: None,
            is_neutral_site: Some(false),
        },
        json!({ "nhl_game_id": 2024020001_i64 }),
    );

    let merged = merge_existing_match(&existing, &incoming, 10, 20);
    assert_eq!(merged.status, "FINISHED");
    assert_eq!((merged.home_score, merged.away_score), (Some(2), Some(3)));
    assert_eq!(merged.winner.as_deref(), Some("AWAY"));
    assert_eq!(
        merged.details,
        MatchDetails::Hockey {
            outcome_type: Some("REG".to_string()),
            game_date: Some("2024-10-08".to_string()),
            season_type: Some("Regular Season".to_string()),
            is_neutral_site: Some(false),
        }
    );
}

#[test]
fn match_details_hockey_deserializes_minimal_json_and_omits_none_fields() {
    let minimal_json = r#"{"sport_type":"hockey"}"#;
    let parsed: MatchDetails = serde_json::from_str(minimal_json).unwrap();
    assert_eq!(
        parsed,
        MatchDetails::Hockey {
            outcome_type: None,
            game_date: None,
            season_type: None,
            is_neutral_site: None,
        }
    );

    let serialized = serde_json::to_value(&parsed).unwrap();
    assert_eq!(serialized, json!({ "sport_type": "hockey" }));
}
