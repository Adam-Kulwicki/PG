// tests/logging.rs
use std::{
    io::{self, Write},
    sync::{Arc, Mutex},
    time::{SystemTime, UNIX_EPOCH},
};

use backend::config::{
    level_ansi_color, ColoredLogFormatter, LogConfig, DEFAULT_LOG_DIR, DEFAULT_LOG_MAX_FILES,
    LOG_FILE_PREFIX,
};
use chrono::Utc;
use tracing::Level;
use tracing_subscriber::{fmt::MakeWriter, layer::SubscriberExt, Registry};

#[derive(Clone, Default)]
struct SharedBuffer(Arc<Mutex<Vec<u8>>>);

struct SharedBufferWriter(Arc<Mutex<Vec<u8>>>);

impl Write for SharedBufferWriter {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.0.lock().unwrap().extend_from_slice(buf);
        Ok(buf.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

impl<'a> MakeWriter<'a> for SharedBuffer {
    type Writer = SharedBufferWriter;

    fn make_writer(&'a self) -> Self::Writer {
        SharedBufferWriter(self.0.clone())
    }
}

impl SharedBuffer {
    fn contents(&self) -> String {
        String::from_utf8(self.0.lock().unwrap().clone()).unwrap()
    }
}

/// Parsowanie zmiennych środowiskowych `LOG_TO_FILE`, `LOG_DIR`, `LOG_MAX_FILES`, `LOG_COLOR`, `LOG_FILE_COLOR`.
#[test]
fn parses_log_config_defaults_and_overrides() {
    assert_eq!(
        LogConfig::parse(None, None, None, None, None),
        LogConfig {
            to_file: false,
            dir: DEFAULT_LOG_DIR.to_string(),
            max_files: Some(DEFAULT_LOG_MAX_FILES),
            color: true,
            file_color: true,
        }
    );

    for truthy in ["true", "TRUE", "1", " yes "] {
        assert!(LogConfig::parse(Some(truthy), None, None, None, None).to_file);
    }
    for falsy in ["false", "0", "no", "", "   ", "maybe"] {
        assert!(!LogConfig::parse(Some(falsy), None, None, None, None).to_file);
    }
    for falsy in ["false", "FALSE", "0", " no "] {
        let cfg = LogConfig::parse(None, None, None, Some(falsy), Some(falsy));
        assert!(!cfg.color);
        assert!(!cfg.file_color);
    }
    // Pusta wartość dla flag domyślnie włączonych zachowuje `true`.
    let empty_colors = LogConfig::parse(None, None, None, Some("   "), Some(""));
    assert!(empty_colors.color);
    assert!(empty_colors.file_color);

    assert_eq!(
        LogConfig::parse(
            Some("true"),
            Some("  /var/log/bankrut  "),
            Some("30"),
            Some("true"),
            Some("false"),
        ),
        LogConfig {
            to_file: true,
            dir: "/var/log/bankrut".to_string(),
            max_files: Some(30),
            color: true,
            file_color: false,
        }
    );

    assert_eq!(
        LogConfig::parse(Some("1"), Some("   "), Some("0"), None, None),
        LogConfig {
            to_file: true,
            dir: DEFAULT_LOG_DIR.to_string(),
            max_files: None,
            color: true,
            file_color: true,
        }
    );

    assert_eq!(
        LogConfig::parse(None, None, Some("invalid"), None, None).max_files,
        Some(DEFAULT_LOG_MAX_FILES)
    );
}

/// Formatter koloruje całe komunikaty wg poziomu (`INFO` zielony, `WARN` żółty, `ERROR` czerwony,
/// `DEBUG` cyjan, `TRACE` magenta), a przy `with_ansi(false)` wypisuje czysty tekst bez kodów ANSI.
#[test]
fn formats_colored_and_plain_log_events() {
    assert_eq!(level_ansi_color(Level::INFO), "\x1b[32m");
    assert_eq!(level_ansi_color(Level::WARN), "\x1b[33m");
    assert_eq!(level_ansi_color(Level::ERROR), "\x1b[1;31m");
    assert_eq!(level_ansi_color(Level::DEBUG), "\x1b[36m");
    assert_eq!(level_ansi_color(Level::TRACE), "\x1b[35m");

    let colored_buf = SharedBuffer::default();
    let colored_sub = Registry::default().with(
        tracing_subscriber::fmt::layer()
            .event_format(ColoredLogFormatter)
            .with_ansi(true)
            .with_writer(colored_buf.clone()),
    );

    tracing::subscriber::with_default(colored_sub, || {
        tracing::info!(season = 2026, "NBA Stats: zapisano mecze");
        tracing::warn!(code = 429, "Limit zapytań");
        tracing::error!("Błąd krytyczny");
        tracing::debug!("Szczegół debug");
        tracing::trace!("Ślad trace");
    });

    let colored = colored_buf.contents();
    assert!(colored.contains("\x1b[32mNBA Stats: zapisano mecze\x1b[0m"));
    assert!(colored.contains("\x1b[32m2026\x1b[0m"));
    assert!(colored.contains("\x1b[33mLimit zapytań\x1b[0m"));
    assert!(colored.contains("\x1b[1;31mBłąd krytyczny\x1b[0m"));
    assert!(colored.contains("\x1b[36mSzczegół debug\x1b[0m"));
    assert!(colored.contains("\x1b[35mŚlad trace\x1b[0m"));

    let plain_buf = SharedBuffer::default();
    let plain_sub = Registry::default().with(
        tracing_subscriber::fmt::layer()
            .event_format(ColoredLogFormatter)
            .with_ansi(false)
            .with_writer(plain_buf.clone()),
    );

    tracing::subscriber::with_default(plain_sub, || {
        tracing::info!(count = 12, "Import zakończony");
        tracing::error!("Błąd połączenia");
    });

    let plain = plain_buf.contents();
    assert!(!plain.contains("\x1b["));
    assert!(plain.contains("INFO"));
    assert!(plain.contains("Import zakończony count=12"));
    assert!(plain.contains("ERROR"));
    assert!(plain.contains("Błąd połączenia"));
}

/// Appender tworzy dzienny plik `backend.log.YYYY-MM-DD` i zapisuje do niego linie logów.
#[test]
fn creates_daily_backend_log_file() {
    let unique = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("bankrut-log-test-{unique}"));
    let cfg = LogConfig {
        to_file: true,
        dir: dir.to_string_lossy().into_owned(),
        max_files: Some(7),
        color: true,
        file_color: true,
    };

    {
        let mut appender = cfg
            .build_file_appender()
            .expect("powinien utworzyć appender");
        writeln!(appender, "test log entry").unwrap();
        appender.flush().unwrap();
    }

    let today = Utc::now().format("%Y-%m-%d").to_string();
    let expected_file = dir.join(format!("{LOG_FILE_PREFIX}.{today}"));
    let content = std::fs::read_to_string(&expected_file).expect("plik logu powinien istnieć");
    assert!(content.contains("test log entry"));

    std::fs::remove_dir_all(&dir).unwrap();
}
