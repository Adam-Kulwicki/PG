// tests/ingest_basketball.rs
use backend::{
    api::{
        basketball::parse_injury_status_filter,
        matches::{normalize_pagination, MAX_MATCHES_LIMIT},
    },
    config::{parse_start_year, resolve_history_years},
    ingest::{
        basketball::{
            nba_player_stats_url, nba_season_type_from_game_id, nba_team_code_from_name,
            nba_team_gamelogs_url, normalize_espn_injury_status, normalize_nba_team_code,
            normalize_nba_team_name, parse_espn_nba_injuries, parse_nba_player_stats,
            parse_nba_schedule, parse_nba_scoreboard, parse_nba_team_gamelogs,
            parse_thesportsdb_events,
        },
        choose_match_date, merge_existing_match, merge_match_details, select_matching_row,
        ExistingMatchRow, IngestedMatch, IngestedParticipant,
    },
    models::match_model::{BasketballTeamStats, MatchDetails},
    state::build_nba_stats_client,
};
use chrono::{DateTime, NaiveDate, Utc};
use serde_json::{json, Value};
use sqlx::types::Json;

fn dt(s: &str) -> DateTime<Utc> {
    DateTime::parse_from_rfc3339(s).unwrap().with_timezone(&Utc)
}

fn sample_stats(min: f64, off_rating: f64) -> BasketballTeamStats {
    BasketballTeamStats {
        min: Some(min),
        off_rating: Some(off_rating),
        ..Default::default()
    }
}

fn sample_nba_ingested(
    date: &str,
    home_name: &str,
    away_name: &str,
    scores: Option<(i32, i32)>,
    external_ids: Value,
    details: MatchDetails,
) -> IngestedMatch {
    let winner = scores.map(|(h, a)| if h > a { "HOME" } else { "AWAY" }.to_string());
    IngestedMatch {
        sport: "BASKETBALL",
        competition_code: "NBA".to_string(),
        competition_name: "NBA".to_string(),
        competition_country: Some("USA".to_string()),
        season: "2024-2025".to_string(),
        match_date: dt(date),
        status: if scores.is_some() {
            "FINISHED"
        } else {
            "SCHEDULED"
        }
        .to_string(),
        home: IngestedParticipant::new(home_name, None),
        away: IngestedParticipant::new(away_name, None),
        home_score: scores.map(|(h, _)| h),
        away_score: scores.map(|(_, a)| a),
        winner,
        details,
        external_ids,
    }
}

/// NBA CDN `scheduleLeagueV2.json`: prawdziwy przycięty fixture (filtrowanie 001/006/TBD,
/// normalizacja "LA Clippers", dogrywka Final/OT, isNeutral, SCHEDULED z wynikiem None i game_date).
#[test]
fn parses_nba_schedule_from_real_fixture() {
    let json = include_str!("fixtures/nba_schedule_sample.json");
    let matches = parse_nba_schedule(json).unwrap();

    // Z 7 meczów w fixture: 001 (Preseason), 006 (NBA Cup) oraz 0022601229 (TBD, teamId=0) muszą odpaść.
    assert_eq!(matches.len(), 4);

    // 1. 0022600093: LA Clippers vs Sacramento Kings (FINISHED, normalizacja nazwy + short_code).
    let lac = &matches[0];
    assert_eq!(lac.external_ids["nba_game_id"], "0022600093");
    assert_eq!(lac.season, "2026-2027");
    assert_eq!(lac.status, "FINISHED");
    assert_eq!(lac.match_date, dt("2026-10-22T02:30:00Z"));
    assert_eq!(lac.home.name, "Los Angeles Clippers");
    assert_eq!(lac.home.short_code.as_deref(), Some("LAC"));
    assert_eq!(lac.home.metadata["nba_team_id"], 1610612746);
    assert_eq!(lac.away.name, "Sacramento Kings");
    assert_eq!(lac.away.short_code.as_deref(), Some("SAC"));
    assert_eq!((lac.home_score, lac.away_score), (Some(121), Some(96)));
    assert_eq!(lac.winner.as_deref(), Some("HOME"));
    match &lac.details {
        MatchDetails::Basketball {
            overtime,
            game_date,
            is_neutral_site,
            season_type,
            ..
        } => {
            assert!(!*overtime);
            assert_eq!(game_date.as_deref(), Some("2026-10-21"));
            assert_eq!(*is_neutral_site, Some(false));
            assert_eq!(season_type.as_deref(), Some("Regular Season"));
        }
        other => panic!("oczekiwano MatchDetails::Basketball, otrzymano {other:?}"),
    }

    // 2. 0022600110: Denver Nuggets vs New Orleans Pelicans (Final/OT -> overtime = true).
    let ot = &matches[1];
    assert_eq!(ot.external_ids["nba_game_id"], "0022600110");
    assert_eq!((ot.home_score, ot.away_score), (Some(141), Some(135)));
    assert!(matches!(
        &ot.details,
        MatchDetails::Basketball {
            overtime: true,
            game_date: Some(d),
            ..
        } if d == "2026-10-24"
    ));

    // 3. 0022600189: mecz na terenie neutralnym w Regular Season (`isNeutral: true`).
    let neutral = &matches[2];
    assert_eq!(neutral.external_ids["nba_game_id"], "0022600189");
    assert_eq!(neutral.winner.as_deref(), Some("AWAY"));
    assert!(matches!(
        &neutral.details,
        MatchDetails::Basketball {
            is_neutral_site: Some(true),
            game_date: Some(d),
            ..
        } if d == "2026-11-07"
    ));

    // 4. 0022600312: SCHEDULED o 19:00 ET = 00:00:00Z następnej doby UTC, z `score: 0` -> `None`.
    let sched = &matches[3];
    assert_eq!(sched.external_ids["nba_game_id"], "0022600312");
    assert_eq!(sched.status, "SCHEDULED");
    assert_eq!(sched.match_date, dt("2026-12-01T00:00:00Z"));
    assert_eq!((sched.home_score, sched.away_score), (None, None));
    assert_eq!(sched.winner, None);
    assert!(matches!(
        &sched.details,
        MatchDetails::Basketball {
            game_date: Some(d),
            overtime: false,
            is_neutral_site: Some(false),
            ..
        } if d == "2026-11-30"
    ));
}

/// NBA CDN `todaysScoreboard_00.json`: prawdziwy fixture (kwarty `periods`, sezon z `gameId`, `game_date`)
/// oraz przypadek dogrywki i statusu LIVE/PPD.
#[test]
fn parses_nba_scoreboard_from_real_fixture() {
    let json = include_str!("fixtures/nba_scoreboard_sample.json");
    let matches = parse_nba_scoreboard(json).unwrap();
    assert_eq!(matches.len(), 2);

    let first = &matches[0];
    assert_eq!(first.external_ids["nba_game_id"], "0022600305");
    assert_eq!(first.season, "2026-2027");
    assert_eq!(first.status, "FINISHED");
    assert_eq!(first.match_date, dt("2026-11-29T20:30:00Z"));
    assert_eq!(first.home.name, "Cleveland Cavaliers");
    assert_eq!(first.home.short_code.as_deref(), Some("CLE"));
    assert_eq!(first.away.name, "Miami Heat");
    assert_eq!(first.away.short_code.as_deref(), Some("MIA"));
    assert_eq!((first.home_score, first.away_score), (Some(119), Some(124)));
    assert_eq!(first.winner.as_deref(), Some("AWAY"));
    match &first.details {
        MatchDetails::Basketball {
            quarters,
            overtime,
            game_date,
            is_neutral_site,
            season_type,
            ..
        } => {
            assert_eq!(quarters, &vec![(29, 36), (29, 20), (20, 32), (41, 36)]);
            assert!(!*overtime);
            assert_eq!(game_date.as_deref(), Some("2026-11-29"));
            assert_eq!(*is_neutral_site, Some(false));
            assert_eq!(season_type.as_deref(), Some("Regular Season"));
        }
        other => panic!("oczekiwano MatchDetails::Basketball, otrzymano {other:?}"),
    }

    let second = &matches[1];
    assert_eq!(second.external_ids["nba_game_id"], "0022600302");
    assert_eq!(second.home.short_code.as_deref(), Some("MEM"));
    assert_eq!(second.away.short_code.as_deref(), Some("LAL"));
    assert_eq!(
        (second.home_score, second.away_score),
        (Some(95), Some(103))
    );

    // Wariant LIVE i dogrywki w Playoffs (`004`).
    let synthetic = r#"{
        "scoreboard": {
            "gameDate": "2026-05-10",
            "games": [
                {
                    "gameId": "0042500211",
                    "gameStatus": 3,
                    "gameStatusText": "Final/OT",
                    "period": 5,
                    "gameTimeUTC": "2026-05-11T00:00:00Z",
                    "gameEt": "2026-05-10T20:00:00Z",
                    "isNeutral": false,
                    "homeTeam": {
                        "teamId": 1610612738, "teamCity": "Boston", "teamName": "Celtics", "teamTricode": "BOS",
                        "score": 115,
                        "periods": [
                            {"period": 1, "score": 25}, {"period": 2, "score": 28},
                            {"period": 3, "score": 24}, {"period": 4, "score": 23},
                            {"period": 5, "score": 15}
                        ]
                    },
                    "awayTeam": {
                        "teamId": 1610612752, "teamCity": "New York", "teamName": "Knicks", "teamTricode": "NYK",
                        "score": 110,
                        "periods": [
                            {"period": 1, "score": 27}, {"period": 2, "score": 26},
                            {"period": 3, "score": 25}, {"period": 4, "score": 22},
                            {"period": 5, "score": 10}
                        ]
                    }
                },
                {
                    "gameId": "0042500212",
                    "gameStatus": 2,
                    "gameStatusText": "Q3 04:12",
                    "period": 3,
                    "gameTimeUTC": "2026-05-11T02:30:00Z",
                    "gameEt": "2026-05-10T22:30:00Z",
                    "homeTeam": {"teamId": 1610612747, "teamCity": "Los Angeles", "teamName": "Lakers", "teamTricode": "LAL", "score": 70, "periods": []},
                    "awayTeam": {"teamId": 1610612743, "teamCity": "Denver", "teamName": "Nuggets", "teamTricode": "DEN", "score": 68, "periods": []}
                }
            ]
        }
    }"#;
    let syn_matches = parse_nba_scoreboard(synthetic).unwrap();
    assert_eq!(syn_matches.len(), 2);
    assert_eq!(syn_matches[0].season, "2025-2026");
    assert!(matches!(
        &syn_matches[0].details,
        MatchDetails::Basketball {
            quarters,
            overtime: true,
            season_type: Some(st),
            ..
        } if quarters.len() == 5 && st == "Playoffs"
    ));
    assert_eq!(syn_matches[1].status, "LIVE");
    assert_eq!(
        (syn_matches[1].home_score, syn_matches[1].away_score),
        (None, None)
    );
}

/// NBA Stats `leaguedashplayerstats` (`Advanced`, `PerGame`): wszystkie 10 metryk pod `prepare_data.py`.
#[test]
fn parses_nba_player_stats_from_real_fixture() {
    let json = include_str!("fixtures/nba_player_stats_sample.json");
    let players = parse_nba_player_stats(json, "2026-27").unwrap();
    assert_eq!(players.len(), 4);

    let wemby = &players[0];
    assert_eq!(wemby.season, "2026-2027");
    assert_eq!(wemby.nba_player_id, 1641705);
    assert_eq!(wemby.player_name, "Victor Wembanyama");
    assert_eq!(wemby.team_short_code, "SAS");
    assert_eq!(wemby.gp, 20);
    assert_eq!(wemby.min, 30.8);
    assert_eq!(wemby.off_rating, Some(121.9));
    assert_eq!(wemby.def_rating, Some(96.1));
    assert_eq!(wemby.net_rating, Some(25.7));
    assert_eq!(wemby.pie, Some(0.255));
    assert_eq!(wemby.usg_pct, Some(0.365));

    let curry = &players[1];
    assert_eq!(curry.nba_player_id, 201939);
    assert_eq!(curry.player_name, "Stephen Curry");
    assert_eq!(curry.team_short_code, "GSW");
    assert_eq!(curry.pie, Some(0.222));

    let url = nba_player_stats_url("2026-27");
    assert!(url.contains("leaguedashplayerstats?"));
    assert!(url.contains("MeasureType=Advanced"));
    assert!(url.contains("PerMode=PerGame"));
    assert!(url.contains("Season=2026-27"));
    assert!(url.contains("SeasonType=Regular+Season"));
}

/// ESPN NBA Injuries: prawdziwy fixture z 6 niestandardowymi kodami drużyn (`GS`, `NO`, `NY`, `SA`, `UTAH`, `WSH`),
/// normalizacją `"LA Clippers"`, statusami `Out` / `Suspension` / `Day-To-Day` oraz datami bez sekund.
#[test]
fn parses_espn_nba_injuries_from_real_fixture() {
    let json = include_str!("fixtures/espn_nba_injuries_sample.json");
    let injuries = parse_espn_nba_injuries(json).unwrap();
    assert_eq!(injuries.len(), 10);

    let by_name = |name: &str| {
        injuries
            .iter()
            .find(|i| i.player_name == name)
            .unwrap_or_else(|| panic!("brak wpisu dla {name}"))
    };

    let landale = by_name("Jock Landale");
    assert_eq!(landale.team_short_code, "ATL");
    assert_eq!(landale.team_name, "Atlanta Hawks");
    assert_eq!(landale.status, "OUT");
    assert_eq!(landale.raw_status, "Out");
    assert_eq!(landale.espn_player_id.as_deref(), Some("3146557"));
    assert_eq!(landale.injury_type.as_deref(), Some("Toe"));
    assert_eq!(
        landale.return_date,
        Some(NaiveDate::from_ymd_opt(2026, 12, 1).unwrap())
    );
    assert_eq!(landale.reported_at, Some(dt("2026-11-29T02:13:00Z")));

    // 6 niestandardowych skrótów ESPN -> oficjalne 3-literowe kody NBA:
    assert_eq!(by_name("Stephen Curry").team_short_code, "GSW");
    assert_eq!(by_name("Zion Williamson").team_short_code, "NOP");
    assert_eq!(by_name("Josh Hart").team_short_code, "NYK");
    assert_eq!(by_name("Tobias Harris").team_short_code, "SAS");
    assert_eq!(by_name("Svi Mykhailiuk").team_short_code, "UTA");
    assert_eq!(by_name("Tristan Vukcevic").team_short_code, "WAS");

    // "LA Clippers" -> "Los Angeles Clippers"
    let lac = by_name("Yanic Konan Niederhauser");
    assert_eq!(lac.team_short_code, "LAC");
    assert_eq!(lac.team_name, "Los Angeles Clippers");

    // Statusy "Suspension" i "Day-To-Day"
    let okpara = by_name("Felix Okpara");
    assert_eq!(okpara.team_short_code, "WAS");
    assert_eq!(okpara.status, "SUSPENSION");

    let giddey = by_name("Josh Giddey");
    assert_eq!(giddey.team_short_code, "CHI");
    assert_eq!(giddey.status, "DAY_TO_DAY");
    assert_eq!(giddey.reported_at, Some(dt("2026-11-29T04:45:00Z")));

    assert_eq!(normalize_espn_injury_status("Out"), "OUT");
    assert_eq!(normalize_espn_injury_status("Day-To-Day"), "DAY_TO_DAY");
    assert_eq!(normalize_espn_injury_status("Suspension"), "SUSPENSION");
    assert_eq!(
        parse_injury_status_filter(Some("out, suspension , Day-To-Day")),
        vec!["OUT", "SUSPENSION", "DAY_TO_DAY"]
    );
}

/// TheSportsDB: wyniki bywają napisami, a `events` może być `null`.
#[test]
fn parses_thesportsdb_events() {
    let json = r#"{
        "events": [
            {"idEvent": "1", "strHomeTeam": "Real Madrid", "strAwayTeam": "Olympiacos",
             "intHomeScore": "88", "intAwayScore": "81",
             "strTimestamp": "2024-10-03T19:30:00", "dateEvent": "2024-10-03", "strTime": "19:30:00"},
            {"idEvent": "2", "strHomeTeam": "Fenerbahce", "strAwayTeam": "Zalgiris",
             "intHomeScore": null, "intAwayScore": null,
             "dateEvent": "2024-10-05", "strTime": "18:00:00"}
        ]
    }"#;

    let matches = parse_thesportsdb_events(json, "2024-2025").unwrap();
    assert_eq!(matches.len(), 2);
    assert_eq!(matches[0].status, "FINISHED");
    assert_eq!(matches[0].winner.as_deref(), Some("HOME"));
    assert_eq!(
        matches[0].match_date.to_rfc3339(),
        "2024-10-03T19:30:00+00:00"
    );
    assert!(matches!(
        &matches[0].details,
        MatchDetails::Basketball { game_date: Some(d), .. } if d == "2024-10-03"
    ));
    assert_eq!(matches[1].status, "SCHEDULED");
    // Brak znacznika czasu: data i godzina składane są z osobnych pól.
    assert_eq!(
        matches[1].match_date.to_rfc3339(),
        "2024-10-05T18:00:00+00:00"
    );

    assert!(parse_thesportsdb_events(r#"{"events": null}"#, "2024-2025")
        .unwrap()
        .is_empty());
}

/// Prawdziwe przycięte odpowiedzi `stats.nba.com` (`Base` + `Advanced`):
/// ułamkowy `MIN` (bez dogrywki), 2OT (`58.0`), mecz neutralny (`@` / `@` -> `is_neutral_site: Some(true)`),
/// `"LA Clippers"`, `game_date` oraz wszystkie 9 metryk `Advanced`.
#[test]
fn parses_nba_team_gamelogs_from_real_fixtures() {
    let base_json = include_str!("fixtures/nba_base_sample.json");
    let adv_json = include_str!("fixtures/nba_advanced_sample.json");

    let matches = parse_nba_team_gamelogs(base_json, adv_json, "Regular Season").unwrap();
    assert_eq!(matches.len(), 4);

    // 1. 2024-12-10: OKC vs. DAL (MIN = 48.033333 -> brak dogrywki).
    let frac = &matches[0];
    assert_eq!(frac.external_ids["nba_game_id"], "0022401203");
    assert_eq!(frac.season, "2024-2025");
    assert_eq!(frac.match_date, dt("2024-12-10T00:00:00Z"));
    assert_eq!(frac.home.name, "Oklahoma City Thunder");
    assert_eq!(frac.away.name, "Dallas Mavericks");
    assert_eq!((frac.home_score, frac.away_score), (Some(118), Some(104)));
    assert_eq!(frac.winner.as_deref(), Some("HOME"));
    match &frac.details {
        MatchDetails::Basketball {
            overtime,
            game_date,
            is_neutral_site,
            season_type,
            home_stats,
            away_stats,
            ..
        } => {
            assert!(!*overtime);
            assert_eq!(game_date.as_deref(), Some("2024-12-10"));
            assert_eq!(*is_neutral_site, Some(false));
            assert_eq!(season_type.as_deref(), Some("Regular Season"));
            let h = home_stats.as_ref().unwrap();
            let a = away_stats.as_ref().unwrap();
            assert_eq!(h.min, Some(48.033333));
            assert_eq!(h.tov, Some(14.0));
            assert_eq!(h.plus_minus, Some(14.0));
            assert_eq!(h.off_rating, Some(118.0));
            assert_eq!(a.off_rating, Some(104.0));
        }
        other => panic!("oczekiwano MatchDetails::Basketball, otrzymano {:?}", other),
    }

    // 2. 2025-01-25: IND @ SAS i SAS @ IND (mecz neutralny w Paryżu; mniejszy TEAM_ID = IND).
    let neutral = &matches[1];
    assert_eq!(neutral.external_ids["nba_game_id"], "0022400633");
    assert_eq!(neutral.home.name, "Indiana Pacers");
    assert_eq!(neutral.away.name, "San Antonio Spurs");
    assert_eq!(neutral.home.metadata["nba_team_id"], 1610612754);
    assert_eq!(neutral.away.metadata["nba_team_id"], 1610612759);
    assert_eq!(
        (neutral.home_score, neutral.away_score),
        (Some(136), Some(98))
    );
    assert_eq!(neutral.winner.as_deref(), Some("HOME"));
    assert!(matches!(
        &neutral.details,
        MatchDetails::Basketball {
            is_neutral_site: Some(true),
            game_date: Some(d),
            ..
        } if d == "2025-01-25"
    ));

    // 3. 2025-04-11: SAC vs. LAC ("LA Clippers" -> "Los Angeles Clippers") + wszystkie metryki.
    let lac = &matches[2];
    assert_eq!(lac.external_ids["nba_game_id"], "0022401184");
    assert_eq!(lac.home.name, "Sacramento Kings");
    assert_eq!(lac.home.short_code.as_deref(), Some("SAC"));
    assert_eq!(lac.away.name, "Los Angeles Clippers");
    assert_eq!(lac.away.short_code.as_deref(), Some("LAC"));
    assert_eq!(lac.away.metadata["nba_team_id"], 1610612746);
    assert_eq!((lac.home_score, lac.away_score), (Some(100), Some(101)));
    assert_eq!(lac.winner.as_deref(), Some("AWAY"));
    match &lac.details {
        MatchDetails::Basketball {
            overtime,
            away_stats,
            ..
        } => {
            assert!(!*overtime);
            let s = away_stats.as_ref().unwrap();
            assert_eq!(s.min, Some(48.0));
            assert_eq!(s.fgm, Some(40.0));
            assert_eq!(s.fga, Some(78.0));
            assert_eq!(s.fg_pct, Some(0.513));
            assert_eq!(s.tov, Some(12.0));
            assert_eq!(s.plus_minus, Some(1.0));
            assert_eq!(s.off_rating, Some(111.0));
            assert_eq!(s.def_rating, Some(107.5));
            assert_eq!(s.net_rating, Some(3.5));
            assert_eq!(s.pace, Some(92.0));
            assert_eq!(s.efg_pct, Some(0.558));
            assert_eq!(s.ts_pct, Some(0.588));
            assert_eq!(s.tm_tov_pct, Some(0.132));
            assert_eq!(s.oreb_pct, Some(0.195));
            assert_eq!(s.pie, Some(0.499));
        }
        other => panic!("oczekiwano MatchDetails::Basketball, otrzymano {:?}", other),
    }

    // 4. 2025-04-13: CLE vs. IND (MIN = 58.0 -> podwójna dogrywka, overtime = true).
    let double_ot = &matches[3];
    assert_eq!(double_ot.external_ids["nba_game_id"], "0022401189");
    assert_eq!(double_ot.home.name, "Cleveland Cavaliers");
    assert_eq!(double_ot.away.name, "Indiana Pacers");
    assert_eq!(
        (double_ot.home_score, double_ot.away_score),
        (Some(118), Some(126))
    );
    assert_eq!(double_ot.winner.as_deref(), Some("AWAY"));
    match &double_ot.details {
        MatchDetails::Basketball {
            overtime,
            away_stats,
            ..
        } => {
            assert!(*overtime);
            let s = away_stats.as_ref().unwrap();
            assert_eq!(s.min, Some(58.0));
            assert_eq!(s.off_rating, Some(99.2));
            assert_eq!(s.def_rating, Some(95.2));
            assert_eq!(s.net_rating, Some(4.1));
            assert_eq!(s.pace, Some(103.86));
            assert_eq!(s.efg_pct, Some(0.445));
            assert_eq!(s.ts_pct, Some(0.49));
            assert_eq!(s.tm_tov_pct, Some(0.102));
            assert_eq!(s.oreb_pct, Some(0.264));
            assert_eq!(s.pie, Some(0.603));
        }
        other => panic!("oczekiwano MatchDetails::Basketball, otrzymano {:?}", other),
    }
}

/// Puste `rowSet` (np. Playoffs przed startem), brak pasującego wiersza w Advanced i błędny JSON.
#[test]
fn handles_empty_and_incomplete_nba_team_gamelogs() {
    let empty = r#"{"resultSets": [{"headers": ["GAME_ID"], "rowSet": []}]}"#;
    assert!(parse_nba_team_gamelogs(empty, empty, "Playoffs")
        .unwrap()
        .is_empty());

    assert!(parse_nba_team_gamelogs("not json", empty, "Regular Season").is_err());
    assert!(parse_nba_team_gamelogs(r#"{"resultSets": []}"#, empty, "Regular Season").is_err());

    let base_one_game = r#"{
        "resultSets": [{
            "headers": ["SEASON_YEAR", "TEAM_ID", "TEAM_ABBREVIATION", "TEAM_NAME", "GAME_ID", "GAME_DATE", "MATCHUP", "MIN", "PTS"],
            "rowSet": [
                ["2024-25", 1, "BOS", "Boston Celtics", "g1", "2024-10-22T00:00:00", "BOS vs. NYK", 48.0, 132],
                ["2024-25", 2, "NYK", "New York Knicks", "g1", "2024-10-22T00:00:00", "NYK @ BOS", 48.0, 109]
            ]
        }]
    }"#;
    let adv_only_one_team = r#"{
        "resultSets": [{
            "headers": ["GAME_ID", "TEAM_ID", "OFF_RATING"],
            "rowSet": [["g1", 1, 125.0]]
        }]
    }"#;
    // Brak drugiego zespołu w Advanced działa jak inner join – niekompletny mecz jest odrzucany.
    assert!(
        parse_nba_team_gamelogs(base_one_game, adv_only_one_team, "Regular Season")
            .unwrap()
            .is_empty()
    );
}

/// Dokładny URL `teamgamelogs`, normalizacja nazw/kodów drużyn i prefiksy `gameId`.
#[test]
fn builds_nba_url_and_normalizes_team_names_and_codes() {
    let url = nba_team_gamelogs_url("2024-25", "Regular Season", "Base");
    assert_eq!(
        url,
        "https://stats.nba.com/stats/teamgamelogs?DateFrom=&DateTo=&GameSegment=&LastNGames=&LeagueID=00&Location=&MeasureType=Base&Month=&OpponentTeamID=&Outcome=&PORound=&PerMode=&Period=&PlayerID=&Season=2024-25&SeasonSegment=&SeasonType=Regular+Season&ShotClockRange=&TeamID=&VsConference=&VsDivision="
    );
    assert_eq!(
        normalize_nba_team_name("LA Clippers"),
        "Los Angeles Clippers"
    );
    assert_eq!(
        normalize_nba_team_name("Charlotte Bobcats"),
        "Charlotte Hornets"
    );
    assert_eq!(normalize_nba_team_name("Boston Celtics"), "Boston Celtics");

    assert_eq!(normalize_nba_team_code("gs"), "GSW");
    assert_eq!(normalize_nba_team_code("no"), "NOP");
    assert_eq!(normalize_nba_team_code("ny"), "NYK");
    assert_eq!(normalize_nba_team_code("sa"), "SAS");
    assert_eq!(normalize_nba_team_code("UTAH"), "UTA");
    assert_eq!(normalize_nba_team_code("wsh"), "WAS");
    assert_eq!(nba_team_code_from_name("LA Clippers"), Some("LAC"));
    assert_eq!(
        nba_team_code_from_name("Golden State Warriors"),
        Some("GSW")
    );

    assert_eq!(
        nba_season_type_from_game_id("0022600001"),
        Some("Regular Season")
    );
    assert_eq!(nba_season_type_from_game_id("0042500101"), Some("Playoffs"));
    assert_eq!(nba_season_type_from_game_id("0012600001"), None);
    assert_eq!(nba_season_type_from_game_id("0062600001"), None);
}

/// Zgodność wsteczna JSONB: stare rekordy bez nowych pól deserializują się bez błędu,
/// a puste pola opcjonalne nie zaśmiecają zserializowanego JSON-a.
#[test]
fn match_details_basketball_serde_compat() {
    let legacy = r#"{"sport_type":"basketball","quarters":[[28,30],[25,29]],"overtime":false}"#;
    let parsed: MatchDetails = serde_json::from_str(legacy).unwrap();
    assert_eq!(
        parsed,
        MatchDetails::Basketball {
            quarters: vec![(28, 30), (25, 29)],
            overtime: false,
            game_date: None,
            is_neutral_site: None,
            season_type: None,
            home_stats: None,
            away_stats: None,
        }
    );

    let serialized = serde_json::to_value(&parsed).unwrap();
    assert!(serialized.get("game_date").is_none());
    assert!(serialized.get("is_neutral_site").is_none());
    assert!(serialized.get("season_type").is_none());
    assert!(serialized.get("home_stats").is_none());
    assert!(serialized.get("away_stats").is_none());
}

/// Deduplikacja i scalanie danych ze `stats.nba.com` i `cdn.nba.com` (przesunięcie UTC,
/// ochrona meczów o 00:00:00Z = 19:00 ET, ochrona back-to-back, teren neutralny i blokada cofania statusu).
#[test]
fn deduplicates_and_merges_nba_sources() {
    // 1. Dokładniejsza godzina UTC zawsze wygrywa z północą.
    assert_eq!(
        choose_match_date(dt("2024-11-05T01:45:00Z"), dt("2024-11-04T00:00:00Z")),
        dt("2024-11-05T01:45:00Z")
    );
    assert_eq!(
        choose_match_date(dt("2024-11-04T00:00:00Z"), dt("2024-11-05T01:45:00Z")),
        dt("2024-11-05T01:45:00Z")
    );

    // 2. Scalanie szczegółów działa symetrycznie w obu kolejnościach źródeł (kwarty + statystyki + game_date + is_neutral_site).
    let from_cdn = MatchDetails::Basketball {
        quarters: vec![(30, 25), (28, 27), (26, 29), (24, 20)],
        overtime: false,
        game_date: Some("2024-11-04".to_string()),
        is_neutral_site: Some(false),
        season_type: Some("Regular Season".to_string()),
        home_stats: None,
        away_stats: None,
    };
    let from_stats = MatchDetails::Basketball {
        quarters: vec![],
        overtime: true,
        game_date: Some("2024-11-04".to_string()),
        is_neutral_site: Some(false),
        season_type: Some("Regular Season".to_string()),
        home_stats: Some(Box::new(sample_stats(53.0, 115.2))),
        away_stats: Some(Box::new(sample_stats(53.0, 108.4))),
    };

    let cdn_then_stats = merge_match_details(from_cdn.clone(), from_stats.clone());
    let stats_then_cdn = merge_match_details(from_stats.clone(), from_cdn.clone());
    assert_eq!(cdn_then_stats, stats_then_cdn);
    match &cdn_then_stats {
        MatchDetails::Basketball {
            quarters,
            overtime,
            game_date,
            is_neutral_site,
            season_type,
            home_stats,
            away_stats,
        } => {
            assert_eq!(quarters.len(), 4);
            assert!(*overtime);
            assert_eq!(game_date.as_deref(), Some("2024-11-04"));
            assert_eq!(*is_neutral_site, Some(false));
            assert_eq!(season_type.as_deref(), Some("Regular Season"));
            assert_eq!(home_stats.as_ref().unwrap().off_rating, Some(115.2));
            assert_eq!(away_stats.as_ref().unwrap().off_rating, Some(108.4));
        }
        other => panic!("oczekiwano MatchDetails::Basketball, otrzymano {:?}", other),
    }

    // 3. Mecz startujący dokładnie o 19:00 EST (`2026-12-01T00:00:00Z` z `scheduleLeagueV2`)
    // nie zostaje cofnięty do `2026-11-30T00:00:00Z`, gdy później wchodzi `teamgamelogs`.
    let existing_7pm_et = ExistingMatchRow {
        id: 9,
        match_date: dt("2026-12-01T00:00:00Z"),
        status: "SCHEDULED".to_string(),
        home_participant_id: 10,
        away_participant_id: 20,
        home_score: None,
        away_score: None,
        winner: None,
        match_details: Json(MatchDetails::Basketball {
            quarters: vec![],
            overtime: false,
            game_date: Some("2026-11-30".to_string()),
            is_neutral_site: Some(false),
            season_type: Some("Regular Season".to_string()),
            home_stats: None,
            away_stats: None,
        }),
        external_ids: Json(json!({ "nba_game_id": "0022600312" })),
    };
    let incoming_gamelog = sample_nba_ingested(
        "2026-11-30T00:00:00Z",
        "Charlotte Hornets",
        "Washington Wizards",
        Some((110, 102)),
        json!({ "nba_game_id": "0022600312" }),
        from_stats.clone(),
    );
    let merged_7pm = merge_existing_match(&existing_7pm_et, &incoming_gamelog, 10, 20);
    assert_eq!(merged_7pm.match_date, dt("2026-12-01T00:00:00Z"));
    assert_eq!(merged_7pm.status, "FINISHED");
    assert_eq!(merged_7pm.home_score, Some(110));

    // 4. Same-source back-to-back 24h później (inny `nba_game_id`) NIE może się scalić.
    let cand_day1_nba_only = ExistingMatchRow {
        id: 3,
        match_date: dt("2024-10-29T00:00:00Z"),
        status: "FINISHED".to_string(),
        home_participant_id: 30,
        away_participant_id: 40,
        home_score: Some(124),
        away_score: Some(106),
        winner: Some("HOME".to_string()),
        match_details: Json(from_stats.clone()),
        external_ids: Json(json!({ "nba_game_id": "0022400116" })),
    };
    let inc_day2_nba_only = sample_nba_ingested(
        "2024-10-30T00:00:00Z",
        "Golden State Warriors",
        "New Orleans Pelicans",
        Some((104, 89)),
        json!({ "nba_game_id": "0022400126" }),
        from_stats.clone(),
    );
    assert_eq!(
        select_matching_row(&[cand_day1_nba_only], &inc_day2_nba_only, 30, 40),
        None
    );

    // 5. Mecz na terenie neutralnym ze zamienionymi stronami: zachowujemy kierunek z bazy i `is_neutral_site`.
    let existing_neutral = ExistingMatchRow {
        id: 4,
        match_date: dt("2025-01-25T17:00:00Z"),
        status: "FINISHED".to_string(),
        home_participant_id: 59, // SAS jako home
        away_participant_id: 54, // IND jako away
        home_score: Some(98),
        away_score: Some(136),
        winner: Some("AWAY".to_string()),
        match_details: Json(MatchDetails::Basketball {
            quarters: vec![(23, 33), (27, 32), (24, 33), (24, 38)],
            overtime: false,
            game_date: Some("2025-01-25".to_string()),
            is_neutral_site: Some(true),
            season_type: Some("Regular Season".to_string()),
            home_stats: None,
            away_stats: None,
        }),
        external_ids: Json(json!({ "nba_game_id": "0022400633" })),
    };
    let inc_neutral_nba = sample_nba_ingested(
        "2025-01-25T00:00:00Z",
        "Indiana Pacers",
        "San Antonio Spurs",
        Some((136, 98)),
        json!({ "nba_game_id": "0022400633" }),
        MatchDetails::Basketball {
            quarters: vec![],
            overtime: false,
            game_date: Some("2025-01-25".to_string()),
            is_neutral_site: Some(true),
            season_type: Some("Regular Season".to_string()),
            home_stats: Some(Box::new(sample_stats(48.0, 133.3))), // IND
            away_stats: Some(Box::new(sample_stats(48.0, 96.1))),  // SAS
        },
    );
    let merged_neutral = merge_existing_match(&existing_neutral, &inc_neutral_nba, 54, 59);
    assert_eq!(merged_neutral.match_date, dt("2025-01-25T17:00:00Z"));
    assert_eq!(merged_neutral.home_score, Some(98));
    assert_eq!(merged_neutral.away_score, Some(136));
    assert_eq!(merged_neutral.winner.as_deref(), Some("AWAY"));
    match merged_neutral.details {
        MatchDetails::Basketball {
            quarters,
            game_date,
            is_neutral_site,
            home_stats,
            away_stats,
            ..
        } => {
            assert_eq!(quarters.len(), 4);
            assert_eq!(game_date.as_deref(), Some("2025-01-25"));
            assert_eq!(is_neutral_site, Some(true));
            assert_eq!(home_stats.unwrap().off_rating, Some(96.1));
            assert_eq!(away_stats.unwrap().off_rating, Some(133.3));
        }
        other => panic!("oczekiwano MatchDetails::Basketball, otrzymano {:?}", other),
    }

    // 6. Zakończony mecz nie cofa się do SCHEDULED, ale może zaktualizować dokładną godzinę UTC.
    let existing_finished_midnight = ExistingMatchRow {
        id: 1,
        match_date: dt("2024-11-04T00:00:00Z"),
        status: "FINISHED".to_string(),
        home_participant_id: 10,
        away_participant_id: 20,
        home_score: Some(109),
        away_score: Some(97),
        winner: Some("HOME".to_string()),
        match_details: Json(from_stats),
        external_ids: Json(json!({ "nba_game_id": "0022400155" })),
    };
    let inc_stale_scheduled = sample_nba_ingested(
        "2024-11-05T01:45:00Z",
        "Houston Rockets",
        "New York Knicks",
        None,
        json!({ "nba_game_id": "0022400155" }),
        from_cdn,
    );
    let kept = merge_existing_match(&existing_finished_midnight, &inc_stale_scheduled, 10, 20);
    assert_eq!(kept.status, "FINISHED");
    assert_eq!(kept.home_score, Some(109));
    assert_eq!(kept.match_date, dt("2024-11-05T01:45:00Z"));
}

/// Konfiguracja roku startowego (`parse_start_year`, `resolve_history_years`) oraz granice paginacji.
#[test]
fn parses_start_year_history_range_and_pagination() {
    assert_eq!(parse_start_year("2018"), Some(2018));
    assert_eq!(parse_start_year("2018-19"), Some(2018));
    assert_eq!(parse_start_year("2018/19"), Some(2018));
    assert_eq!(parse_start_year("2018-2019"), Some(2018));
    assert_eq!(parse_start_year("2018-bad"), None);
    assert_eq!(parse_start_year("99"), None);

    assert_eq!(
        resolve_history_years(Some(2018), 2026),
        vec![2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025]
    );
    assert_eq!(resolve_history_years(None, 2026), vec![2024, 2025]);
    assert!(resolve_history_years(Some(2026), 2026).is_empty());
    assert!(resolve_history_years(Some(2028), 2026).is_empty());

    assert_eq!(normalize_pagination(None, None), (None, 0));
    assert_eq!(normalize_pagination(Some(0), Some(-5)), (Some(1), 0));
    assert_eq!(
        normalize_pagination(Some(10_000), Some(250)),
        (Some(MAX_MATCHES_LIMIT), 250)
    );
}

/// Konfiguracja opcjonalnego proxy `NBA_API_PROXY` nie panikuje przy błędnym adresie.
#[test]
fn builds_nba_stats_client_with_optional_proxy() {
    let fallback = reqwest::Client::new();
    let _direct = build_nba_stats_client(None, &fallback);
    let _proxied = build_nba_stats_client(Some("http://127.0.0.1:8080"), &fallback);
    let _invalid_fallback = build_nba_stats_client(Some("://bad proxy url"), &fallback);
}
