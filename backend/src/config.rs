// src/config.rs
//! Konfiguracja aplikacji wczytywana ze zmiennych środowiskowych (ustawianych w docker-compose.yml).

use std::{env, fmt};

use argon2::password_hash::rand_core::{OsRng, RngCore};
use chrono::{SecondsFormat, Utc};
use rust_decimal::Decimal;
use tracing::{
    field::{Field, Visit},
    Event, Level, Subscriber,
};
use tracing_appender::rolling::{RollingFileAppender, Rotation};
use tracing_subscriber::{
    fmt::{format::Writer, FmtContext, FormatEvent, FormatFields, FormattedFields},
    registry::LookupSpan,
};

use crate::domain::odds::default_bookmaker_margin;

/// Domyślny czas ważności tokenu JWT w godzinach (`JWT_TTL_HOURS`).
pub const DEFAULT_JWT_TTL_HOURS: u64 = 24;

/// Minimalna zalecana długość sekretu `JWT_SECRET` (w bajtach/znakach).
pub const MIN_RECOMMENDED_JWT_SECRET_LEN: usize = 32;

/// Domyślny kapitał początkowy nadawany nowym użytkownikom przy rejestracji (`USER_INITIAL_BANKROLL`).
pub fn default_user_initial_bankroll() -> Decimal {
    Decimal::from(1000)
}

/// Generuje bezpieczny losowy 32-bajtowy sekret (64 znaki hex) jako fallback, gdy brak `JWT_SECRET`.
fn generate_ephemeral_jwt_secret() -> String {
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    let mut out = String::with_capacity(64);
    for b in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

/// Domyślny katalog zapisu dziennych plików logów (`LOG_DIR`).
pub const DEFAULT_LOG_DIR: &str = "logs";

/// Domyślny limit przechowywanych dziennych plików logów (`LOG_MAX_FILES`).
pub const DEFAULT_LOG_MAX_FILES: usize = 14;

/// Prefiks nazw plików logów tworzących wzorzec `backend.log.YYYY-MM-DD`.
pub const LOG_FILE_PREFIX: &str = "backend.log";

/// Sekwencje kolorów ANSI dla poszczególnych poziomów logowania:
/// * `INFO` — zielony (`\x1b[32m`),
/// * `WARN` — żółty (`\x1b[33m`),
/// * `ERROR` — pogrubiony czerwony (`\x1b[1;31m`),
/// * `DEBUG` — cyjan (`\x1b[36m`),
/// * `TRACE` — magenta (`\x1b[35m`).
pub fn level_ansi_color(level: Level) -> &'static str {
    match level {
        Level::INFO => "\x1b[32m",
        Level::WARN => "\x1b[33m",
        Level::ERROR => "\x1b[1;31m",
        Level::DEBUG => "\x1b[36m",
        Level::TRACE => "\x1b[35m",
    }
}

const ANSI_DIM: &str = "\x1b[2m";
const ANSI_BOLD: &str = "\x1b[1m";
const ANSI_RESET: &str = "\x1b[0m";

/// Zbiera komunikat główny (`message`) oraz pozostałe pola strukturalne zdarzenia `tracing`.
#[derive(Default)]
struct EventFieldCollector {
    message: Option<String>,
    fields: Vec<(String, String)>,
}

impl Visit for EventFieldCollector {
    fn record_str(&mut self, field: &Field, value: &str) {
        if field.name() == "message" {
            self.message = Some(value.to_string());
        } else {
            self.fields
                .push((field.name().to_string(), value.to_string()));
        }
    }

    fn record_debug(&mut self, field: &Field, value: &dyn fmt::Debug) {
        let rendered = format!("{value:?}");
        if field.name() == "message" {
            self.message = Some(rendered);
        } else {
            self.fields.push((field.name().to_string(), rendered));
        }
    }
}

/// Formatter zdarzeń `tracing` kolorujący etykietę poziomu, treść komunikatu oraz wartości pól
/// zgodnie z poziomem logu (`INFO` zielony, `WARN` żółty, `ERROR` czerwony, `DEBUG` cyjan, `TRACE` magenta).
///
/// Gdy warstwa ma ustawione `.with_ansi(false)`, zapisuje czysty tekst bez sekwencji ANSI.
#[derive(Clone, Copy, Debug, Default)]
pub struct ColoredLogFormatter;

impl<S, N> FormatEvent<S, N> for ColoredLogFormatter
where
    S: Subscriber + for<'a> LookupSpan<'a>,
    N: for<'a> FormatFields<'a> + 'static,
{
    fn format_event(
        &self,
        ctx: &FmtContext<'_, S, N>,
        mut writer: Writer<'_>,
        event: &Event<'_>,
    ) -> fmt::Result {
        let meta = event.metadata();
        let level = *meta.level();
        let ansi = writer.has_ansi_escapes();
        let color = level_ansi_color(level);
        let timestamp = Utc::now().to_rfc3339_opts(SecondsFormat::Micros, true);

        if ansi {
            write!(
                writer,
                "{ANSI_DIM}{timestamp}{ANSI_RESET} {color}{level:>5}{ANSI_RESET} "
            )?;
        } else {
            write!(writer, "{timestamp} {level:>5} ")?;
        }

        if let Some(scope) = ctx.event_scope() {
            let mut wrote_span = false;
            for span in scope.from_root() {
                if wrote_span {
                    write!(writer, ":")?;
                }
                if ansi {
                    write!(writer, "{ANSI_BOLD}{}{ANSI_RESET}", span.name())?;
                } else {
                    write!(writer, "{}", span.name())?;
                }
                let ext = span.extensions();
                if let Some(fields) = ext.get::<FormattedFields<N>>() {
                    if !fields.is_empty() {
                        write!(writer, "{{{fields}}}")?;
                    }
                }
                wrote_span = true;
            }
            if wrote_span {
                write!(writer, ": ")?;
            }
        }

        if ansi {
            write!(writer, "{ANSI_DIM}{}:{ANSI_RESET}", meta.target())?;
        } else {
            write!(writer, "{}:", meta.target())?;
        }

        let mut collector = EventFieldCollector::default();
        event.record(&mut collector);

        if let Some(message) = collector.message {
            if ansi {
                write!(writer, " {color}{message}{ANSI_RESET}")?;
            } else {
                write!(writer, " {message}")?;
            }
        }

        for (key, value) in collector.fields {
            if ansi {
                write!(
                    writer,
                    " {ANSI_DIM}{key}={ANSI_RESET}{color}{value}{ANSI_RESET}"
                )?;
            } else {
                write!(writer, " {key}={value}")?;
            }
        }

        writeln!(writer)
    }
}

/// Parsuje opcjonalną flagę logiczną ze środowiska, używając `default` dla pustej/brakującej wartości.
fn parse_bool_flag(raw: Option<&str>, default: bool) -> bool {
    match raw.map(str::trim).filter(|v| !v.is_empty()) {
        Some(v) if default => !matches!(v.to_ascii_lowercase().as_str(), "false" | "0" | "no"),
        Some(v) => matches!(v.to_ascii_lowercase().as_str(), "true" | "1" | "yes"),
        None => default,
    }
}

/// Ustawienia logowania (`LOG_TO_FILE`, `LOG_DIR`, `LOG_MAX_FILES`, `LOG_COLOR`, `LOG_FILE_COLOR`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LogConfig {
    /// Czy zapisywać logi również do plików (`LOG_TO_FILE`, domyślnie `false`).
    pub to_file: bool,
    /// Katalog docelowy na pliki logów (`LOG_DIR`, domyślnie `logs`).
    pub dir: String,
    /// Maksymalna liczba przechowywanych plików dziennych (`None` = bez limitu przy `0`).
    pub max_files: Option<usize>,
    /// Czy kolorować logi na `stdout` kodami ANSI (`LOG_COLOR`, domyślnie `true`).
    pub color: bool,
    /// Czy zapisywać kody kolorów ANSI także w plikach `backend.log.*` pod `tail -f` (`LOG_FILE_COLOR`, domyślnie `true`).
    pub file_color: bool,
}

impl LogConfig {
    /// Parsuje opcjonalne wartości tekstowe ze środowiska do [`LogConfig`].
    pub fn parse(
        to_file: Option<&str>,
        dir: Option<&str>,
        max_files: Option<&str>,
        color: Option<&str>,
        file_color: Option<&str>,
    ) -> Self {
        let to_file = parse_bool_flag(to_file, false);
        let color = parse_bool_flag(color, true);
        let file_color = parse_bool_flag(file_color, true);

        let dir = dir
            .map(str::trim)
            .filter(|v| !v.is_empty())
            .unwrap_or(DEFAULT_LOG_DIR)
            .to_string();

        let max_files = match max_files.map(str::trim).filter(|v| !v.is_empty()) {
            Some(raw) => match raw.parse::<usize>() {
                Ok(0) => None,
                Ok(n) => Some(n),
                Err(_) => Some(DEFAULT_LOG_MAX_FILES),
            },
            None => Some(DEFAULT_LOG_MAX_FILES),
        };

        Self {
            to_file,
            dir,
            max_files,
            color,
            file_color,
        }
    }

    /// Wczytuje konfigurację logowania ze zmiennych środowiskowych.
    pub fn from_env() -> Self {
        Self::parse(
            env::var("LOG_TO_FILE").ok().as_deref(),
            env::var("LOG_DIR").ok().as_deref(),
            env::var("LOG_MAX_FILES").ok().as_deref(),
            env::var("LOG_COLOR").ok().as_deref(),
            env::var("LOG_FILE_COLOR").ok().as_deref(),
        )
    }

    /// Tworzy katalog `dir` i buduje dzienny appender `backend.log.YYYY-MM-DD`.
    pub fn build_file_appender(
        &self,
    ) -> Result<RollingFileAppender, Box<dyn std::error::Error + Send + Sync>> {
        std::fs::create_dir_all(&self.dir)?;
        let mut builder = RollingFileAppender::builder()
            .rotation(Rotation::DAILY)
            .filename_prefix(LOG_FILE_PREFIX);
        if let Some(limit) = self.max_files {
            builder = builder.max_log_files(limit);
        }
        Ok(builder.build(&self.dir)?)
    }
}

/// Źródło danych piłki nożnej wybierane zmienną `INGEST_FOOTBALL_SOURCE`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum FootballIngestSource {
    /// Historia i statystyki z `football-data.co.uk`, bieżący sezon z Football-Data.org (gdy jest klucz) lub CSV.
    #[default]
    Auto,
    /// Wyłącznie `football-data.co.uk` (plus ewentualne wzbogacenie ClubElo).
    FootballDataUk,
    /// Wyłącznie `api.football-data.org/v4` (tryb awaryjny, gdy `football-data.co.uk` jest niedostępne).
    FootballData,
}

impl FootballIngestSource {
    /// Rozpoznaje tryb pracy importu piłki nożnej; nieznana wartość zwraca domyślny tryb `Auto`.
    pub fn parse(raw: &str) -> Self {
        match raw.trim().to_ascii_lowercase().as_str() {
            "football_data_uk" | "football-data-uk" | "footballdatauk" | "csv" => {
                Self::FootballDataUk
            }
            "football_data" | "football-data" | "footballdata" => Self::FootballData,
            _ => Self::Auto,
        }
    }
}

/// Parsuje rok startowy sezonu ze zmiennej środowiskowej (`2018`, `2018-19`, `2018/19`, `2018-2019`).
pub fn parse_start_year(raw: &str) -> Option<i32> {
    let cleaned = raw.trim().replace('/', "-");
    let (start_part, end_part) = match cleaned.split_once('-') {
        Some((s, e)) => (s.trim(), Some(e.trim())),
        None => (cleaned.as_str(), None),
    };
    if start_part.len() != 4 {
        return None;
    }
    let year = start_part.parse::<i32>().ok()?;
    if !(1900..=2100).contains(&year) {
        return None;
    }
    if let Some(end) = end_part {
        if !matches!(end.len(), 2 | 4) || end.parse::<u32>().is_err() {
            return None;
        }
    }
    Some(year)
}

/// Wyznacza listę lat/sezonów historycznych do pobrania:
/// * `Some(start)` dla `start < current` → `start..current`,
/// * `Some(start)` dla `start >= current` → pusta lista (bieżący sezon obsługiwany osobno),
/// * `None` → dwa ostatnie zakończone lata/sezony (`[current - 2, current - 1]`).
pub fn resolve_history_years(start_year: Option<i32>, current: i32) -> Vec<i32> {
    match start_year {
        Some(start) if start < current => (start..current).collect(),
        Some(start) if start > current => {
            tracing::warn!(
                start_year = start,
                current,
                "Rok startowy historii przekracza bieżący sezon – pobieram wyłącznie bieżący sezon"
            );
            Vec::new()
        }
        Some(_) => Vec::new(),
        None => vec![current - 2, current - 1],
    }
}

/// Ustawienia serwera, bazy danych i kluczy do zewnętrznych API sportowych.
#[derive(Clone, Debug)]
pub struct Config {
    /// Adres połączenia z PostgreSQL (zmienna `DATABASE_URL`, wymagana).
    pub database_url: String,
    /// Adres, na którym nasłuchuje serwer (zmienna `HOST`, domyślnie `0.0.0.0`).
    pub host: String,
    /// Port serwera (zmienna `PORT`, domyślnie `3000`).
    pub port: u16,
    /// Klucz do Football-Data.org (opcjonalny – bez niego bieżący sezon piłki obsługuje `football-data.co.uk`).
    pub football_data_api_key: Option<String>,
    /// Klucz Bearer do PandaScore Free (`/csgo/*` dla CS2; opcjonalny).
    pub pandascore_api_key: Option<String>,
    /// Token dostępu Kaggle (`KAGGLE_API_TOKEN`, np. `KGAT_...`; opcjonalny).
    pub kaggle_api_token: Option<String>,
    /// Czy uruchamiać cykliczny import danych sportowych (`INGEST_ENABLED`, domyślnie `true`).
    pub ingest_enabled: bool,
    /// Co ile minut powtarzać import bieżących danych (`INGEST_INTERVAL_MINUTES`, domyślnie 60).
    pub ingest_interval_minutes: u64,
    /// Rok startowy historii piłki nożnej, np. `2022` lub `2022-23`
    /// (`INGEST_FOOTBALL_START_SEASON`; brak = dwa ostatnie zakończone sezony).
    pub ingest_football_start_season: Option<i32>,
    /// Strategia wyboru źródła meczów piłki nożnej (`INGEST_FOOTBALL_SOURCE`, domyślnie `auto`).
    pub ingest_football_source: FootballIngestSource,
    /// Czy wzbogacać mecze piłkarskie o przedmeczowe ratingi ClubElo (`INGEST_FOOTBALL_CLUBELO_ENABLED`, domyślnie `true`).
    pub ingest_football_clubelo_enabled: bool,
    /// Kody lig piłkarskich do importu, np. `PL,PD,BL1,SA,FL1` (`INGEST_FOOTBALL_LEAGUES`, domyślnie `PL`).
    pub ingest_football_leagues: Vec<String>,
    /// Rok startowy historii NBA, np. `2018` lub `2018-19`
    /// (`INGEST_NBA_START_SEASON`; brak = dwa ostatnie zakończone sezony).
    pub ingest_nba_start_season: Option<i32>,
    /// Czy synchronizować bieżący raport kontuzji NBA z ESPN (`INGEST_NBA_INJURIES_ENABLED`, domyślnie `true`).
    pub ingest_nba_injuries_enabled: bool,
    /// Opcjonalne proxy HTTP/HTTPS wyłącznie dla `stats.nba.com` i `cdn.nba.com` (`NBA_API_PROXY`).
    pub nba_api_proxy: Option<String>,
    /// Limit czasu pojedynczego zapytania do `stats.nba.com` w sekundach (`NBA_STATS_TIMEOUT_SECS`, domyślnie `90`).
    pub nba_stats_timeout_secs: u64,
    /// Pauza między kolejnymi zapytaniami do `stats.nba.com` w ms (`NBA_STATS_DELAY_MS`, domyślnie `1500`).
    pub nba_stats_delay_ms: u64,
    /// Rok startowy historii tenisa z archiwum Sackmanna, np. `2022`
    /// (`INGEST_TENNIS_START_YEAR`; brak = dwa ostatnie zakończone lata).
    pub ingest_tennis_start_year: Option<i32>,
    /// Toury tenisowe do importu: `ATP`, `WTA` (`INGEST_TENNIS_TOURS`, domyślnie `ATP`).
    pub ingest_tennis_tours: Vec<String>,
    /// Opcjonalny rok startowy filtrowania meczów CS2 z Kaggle CSV (`INGEST_CS2_START_YEAR`; brak = cały zbiór).
    pub ingest_cs2_start_year: Option<i32>,
    /// Rok startowy historii NHL, np. `2018` lub `2018-19`
    /// (`INGEST_NHL_START_SEASON`; brak = dwa ostatnie zakończone sezony).
    pub ingest_nhl_start_season: Option<i32>,
    /// Identyfikator ligi Euroligi w TheSportsDB (`THESPORTSDB_EUROLEAGUE_ID`);
    /// bez niego Euroliga jest pomijana.
    pub thesportsdb_euroleague_id: Option<String>,
    /// Marża bukmacherska stosowana przy wyliczaniu kursów `MARKET_AVG` (`BOOKMAKER_MARGIN`, domyślnie `0.05`).
    pub bookmaker_margin: Decimal,
    /// Sekret HMAC-SHA256 do podpisywania tokenów JWT (`JWT_SECRET`).
    pub jwt_secret: String,
    /// Czas ważności tokenu JWT w godzinach (`JWT_TTL_HOURS`, domyślnie `24`, min. `1`).
    pub jwt_ttl_hours: u64,
    /// Kapitał startowy nadawany nowym użytkownikom po stronie serwera (`USER_INITIAL_BANKROLL`, domyślnie `1000.00`).
    pub user_initial_bankroll: Decimal,
}

/// Wczytuje listę wartości rozdzielonych przecinkami; puste i niepoprawne elementy są pomijane.
fn env_list<T: std::str::FromStr>(name: &str) -> Vec<T> {
    env::var(name)
        .unwrap_or_default()
        .split(',')
        .map(str::trim)
        .filter(|item| !item.is_empty())
        .filter_map(|item| item.parse::<T>().ok())
        .collect()
}

/// Wczytuje zmienną środowiskową jako `Option<String>`, traktując pusty napis jako brak wartości.
fn env_non_empty(name: &str) -> Option<String> {
    env::var(name)
        .ok()
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
}

/// Wczytuje rok startowy historii ze zmiennej `new_var` (np. `2018` lub `2018-19`).
/// Jeśli `new_var` jest pusta, a w środowisku istnieje przestarzała zmienna listowa `legacy_var`,
/// wyznacza najmniejszy poprawny rok z listy i loguje ostrzeżenie.
fn env_start_year(new_var: &str, legacy_var: Option<&str>) -> Option<i32> {
    if let Some(raw) = env_non_empty(new_var) {
        let parsed = parse_start_year(&raw);
        if parsed.is_none() {
            tracing::warn!(
                var = new_var,
                value = %raw,
                "Niepoprawny format roku startowego – używam wartości domyślnej (2 ostatnie sezony)"
            );
        }
        return parsed;
    }

    if let Some(old_var) = legacy_var {
        if let Some(raw_legacy) = env_non_empty(old_var) {
            let min_year = raw_legacy.split(',').filter_map(parse_start_year).min();
            tracing::warn!(
                old_var,
                new_var,
                resolved_start_year = ?min_year,
                "Zmienna jest przestarzała – zastąp ją nową zmienną roku startowego"
            );
            return min_year;
        }
    }

    None
}

impl Config {
    /// Wczytuje konfigurację ze zmiennych środowiskowych.
    /// Panikuje z czytelnym komunikatem, jeśli brakuje `DATABASE_URL` lub `PORT` jest niepoprawny.
    pub fn from_env() -> Self {
        // Adres bazy jest jedyną zmienną bez wartości domyślnej
        let database_url = env::var("DATABASE_URL").expect(
            "BŁĄD KRYTYCZNY: Zmienna DATABASE_URL musi być ustawiona w docker-compose.yml!",
        );

        let host = env::var("HOST").unwrap_or_else(|_| "0.0.0.0".to_string());

        let port = env::var("PORT")
            .unwrap_or_else(|_| "3000".to_string())
            .parse::<u16>()
            .expect("BŁĄD: Zmienna PORT musi być poprawną liczbą (u16)");

        // Klucze API są opcjonalne – puste zmienne z `.env` nie udają aktywnego klucza
        let football_data_api_key = env_non_empty("FOOTBALL_DATA_API_KEY");
        let pandascore_api_key = env_non_empty("PANDASCORE_API_KEY");
        let kaggle_api_token = env_non_empty("KAGGLE_API_TOKEN");

        let ingest_enabled = env::var("INGEST_ENABLED")
            .map(|v| !matches!(v.trim().to_ascii_lowercase().as_str(), "false" | "0" | "no"))
            .unwrap_or(true);

        let ingest_interval_minutes = env::var("INGEST_INTERVAL_MINUTES")
            .ok()
            .and_then(|v| v.trim().parse::<u64>().ok())
            .unwrap_or(60);

        let ingest_football_source = match env_non_empty("INGEST_FOOTBALL_SOURCE") {
            Some(raw) => {
                let parsed = FootballIngestSource::parse(&raw);
                if parsed == FootballIngestSource::Auto && !raw.trim().eq_ignore_ascii_case("auto")
                {
                    tracing::warn!(
                        value = %raw,
                        "Nieznana wartość INGEST_FOOTBALL_SOURCE – używam trybu auto"
                    );
                }
                parsed
            }
            None => FootballIngestSource::Auto,
        };

        let ingest_football_clubelo_enabled = env::var("INGEST_FOOTBALL_CLUBELO_ENABLED")
            .map(|v| !matches!(v.trim().to_ascii_lowercase().as_str(), "false" | "0" | "no"))
            .unwrap_or(true);

        let mut ingest_football_leagues: Vec<String> =
            env_list::<String>("INGEST_FOOTBALL_LEAGUES")
                .into_iter()
                .map(|l| l.to_ascii_uppercase())
                .collect();
        if ingest_football_leagues.is_empty() {
            ingest_football_leagues.push("PL".to_string());
        }

        let ingest_nba_injuries_enabled = env::var("INGEST_NBA_INJURIES_ENABLED")
            .map(|v| !matches!(v.trim().to_ascii_lowercase().as_str(), "false" | "0" | "no"))
            .unwrap_or(true);

        let nba_api_proxy = env_non_empty("NBA_API_PROXY");
        let nba_stats_timeout_secs = env::var("NBA_STATS_TIMEOUT_SECS")
            .ok()
            .and_then(|v| v.trim().parse::<u64>().ok())
            .unwrap_or(90);
        let nba_stats_delay_ms = env::var("NBA_STATS_DELAY_MS")
            .ok()
            .and_then(|v| v.trim().parse::<u64>().ok())
            .unwrap_or(1500);

        let mut ingest_tennis_tours: Vec<String> = env_list::<String>("INGEST_TENNIS_TOURS")
            .into_iter()
            .map(|t| t.to_ascii_uppercase())
            .collect();
        if ingest_tennis_tours.is_empty() {
            ingest_tennis_tours.push("ATP".to_string());
        }

        let ingest_football_start_season = env_start_year(
            "INGEST_FOOTBALL_START_SEASON",
            Some("INGEST_FOOTBALL_SEASONS"),
        );
        let ingest_nba_start_season =
            env_start_year("INGEST_NBA_START_SEASON", Some("INGEST_NBA_SEASONS"));
        let ingest_tennis_start_year =
            env_start_year("INGEST_TENNIS_START_YEAR", Some("INGEST_TENNIS_YEARS"));
        let ingest_cs2_start_year = env_start_year("INGEST_CS2_START_YEAR", None);
        let ingest_nhl_start_season = env_start_year("INGEST_NHL_START_SEASON", None);

        let bookmaker_margin = match env_non_empty("BOOKMAKER_MARGIN") {
            Some(raw) => match raw.parse::<Decimal>() {
                Ok(m) if m >= Decimal::ZERO && m < Decimal::ONE => m,
                _ => {
                    tracing::warn!(
                        value = %raw,
                        "Niepoprawna wartość BOOKMAKER_MARGIN (oczekiwano [0.00, 1.00)) – używam 0.05"
                    );
                    default_bookmaker_margin()
                }
            },
            None => default_bookmaker_margin(),
        };

        let jwt_secret = match env_non_empty("JWT_SECRET") {
            Some(secret) => {
                if secret.len() < MIN_RECOMMENDED_JWT_SECRET_LEN {
                    tracing::warn!(
                        len = secret.len(),
                        min_recommended = MIN_RECOMMENDED_JWT_SECRET_LEN,
                        "JWT_SECRET jest krótszy niż zalecane 32 znaki – ustaw silniejszy sekret w .env"
                    );
                }
                secret
            }
            None => {
                tracing::warn!(
                    "Brak zmiennej JWT_SECRET – wygenerowano jednorazowy losowy sekret (tokeny JWT wygasną po restarcie serwera)"
                );
                generate_ephemeral_jwt_secret()
            }
        };

        let jwt_ttl_hours = match env_non_empty("JWT_TTL_HOURS") {
            Some(raw) => match raw.parse::<u64>() {
                Ok(hours) if hours >= 1 => hours,
                _ => {
                    tracing::warn!(
                        value = %raw,
                        "Niepoprawna wartość JWT_TTL_HOURS (oczekiwano liczby >= 1) – używam 24"
                    );
                    DEFAULT_JWT_TTL_HOURS
                }
            },
            None => DEFAULT_JWT_TTL_HOURS,
        };

        let user_initial_bankroll = match env_non_empty("USER_INITIAL_BANKROLL") {
            Some(raw) => match raw.parse::<Decimal>() {
                Ok(val) if val > Decimal::ZERO && val.round_dp(2) == val => val,
                _ => {
                    tracing::warn!(
                        value = %raw,
                        "Niepoprawna wartość USER_INITIAL_BANKROLL (oczekiwano > 0, maks. 2 miejsca po przecinku) – używam 1000.00"
                    );
                    default_user_initial_bankroll()
                }
            },
            None => default_user_initial_bankroll(),
        };

        Self {
            ingest_enabled,
            ingest_interval_minutes,
            ingest_football_start_season,
            ingest_football_source,
            ingest_football_clubelo_enabled,
            ingest_football_leagues,
            ingest_nba_start_season,
            ingest_nba_injuries_enabled,
            nba_api_proxy,
            nba_stats_timeout_secs,
            nba_stats_delay_ms,
            ingest_tennis_start_year,
            ingest_tennis_tours,
            ingest_cs2_start_year,
            ingest_nhl_start_season,
            thesportsdb_euroleague_id: env_non_empty("THESPORTSDB_EUROLEAGUE_ID"),
            bookmaker_margin,
            jwt_secret,
            jwt_ttl_hours,
            user_initial_bankroll,
            database_url,
            host,
            port,
            football_data_api_key,
            pandascore_api_key,
            kaggle_api_token,
        }
    }

    /// Zwraca adres w formacie `host:port`, np. `0.0.0.0:3000`.
    pub fn bind_address(&self) -> String {
        format!("{}:{}", self.host, self.port)
    }
}
