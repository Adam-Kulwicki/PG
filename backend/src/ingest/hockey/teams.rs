// src/ingest/hockey/teams.rs
//! Kanoniczna normalizacja kodów i nazw drużyn NHL.
//!
//! `ARI` (Arizona Coyotes) i `UTA` (Utah Mammoth) pozostają osobnymi uczestnikami
//! zgodnie z oficjalną historią NHL; dla `UTA` ujednolicamy historyczną nazwę
//! `"Utah Hockey Club"` do `"Utah Mammoth"`.

/// Normalizuje skrót drużyny NHL do oficjalnego 3-literowego kodu wielkimi literami.
pub fn normalize_nhl_team_code(raw_code: &str) -> String {
    match raw_code.trim().to_ascii_uppercase().as_str() {
        "UTAH" => "UTA".to_string(),
        "LA" => "LAK".to_string(),
        "NJ" => "NJD".to_string(),
        "SJ" => "SJS".to_string(),
        "TB" => "TBL".to_string(),
        "WAS" => "WSH".to_string(),
        other => other.to_string(),
    }
}

/// Zwraca kanoniczną nazwę drużyny NHL dla znanego aliasu lub oryginalną nazwę bez zmian.
pub fn normalize_nhl_team_name(raw_name: &str) -> &str {
    match raw_name.trim() {
        "Utah Hockey Club" | "Utah HC" | "Utah" => "Utah Mammoth",
        "Montréal Canadiens" | "Montreal Canadiens" => "Montreal Canadiens",
        "St Louis Blues" => "St. Louis Blues",
        other => other,
    }
}

/// Zwraca kanoniczną pełną nazwę drużyny NHL na podstawie oficjalnego 3-literowego kodu.
/// Dla nieznanych kodów zwraca `None`.
pub fn find_nhl_team_name_by_code(team_code: &str) -> Option<&'static str> {
    match normalize_nhl_team_code(team_code).as_str() {
        "ANA" => Some("Anaheim Ducks"),
        "ARI" => Some("Arizona Coyotes"),
        "BOS" => Some("Boston Bruins"),
        "BUF" => Some("Buffalo Sabres"),
        "CAR" => Some("Carolina Hurricanes"),
        "CBJ" => Some("Columbus Blue Jackets"),
        "CGY" => Some("Calgary Flames"),
        "CHI" => Some("Chicago Blackhawks"),
        "COL" => Some("Colorado Avalanche"),
        "DAL" => Some("Dallas Stars"),
        "DET" => Some("Detroit Red Wings"),
        "EDM" => Some("Edmonton Oilers"),
        "FLA" => Some("Florida Panthers"),
        "LAK" => Some("Los Angeles Kings"),
        "MIN" => Some("Minnesota Wild"),
        "MTL" => Some("Montreal Canadiens"),
        "NJD" => Some("New Jersey Devils"),
        "NSH" => Some("Nashville Predators"),
        "NYI" => Some("New York Islanders"),
        "NYR" => Some("New York Rangers"),
        "OTT" => Some("Ottawa Senators"),
        "PHI" => Some("Philadelphia Flyers"),
        "PIT" => Some("Pittsburgh Penguins"),
        "SEA" => Some("Seattle Kraken"),
        "SJS" => Some("San Jose Sharks"),
        "STL" => Some("St. Louis Blues"),
        "TBL" => Some("Tampa Bay Lightning"),
        "TOR" => Some("Toronto Maple Leafs"),
        "UTA" => Some("Utah Mammoth"),
        "VAN" => Some("Vancouver Canucks"),
        "VGK" => Some("Vegas Golden Knights"),
        "WPG" => Some("Winnipeg Jets"),
        "WSH" => Some("Washington Capitals"),
        _ => None,
    }
}

/// Wyznacza pełną kanoniczną nazwę drużyny NHL.
///
/// W pierwszej kolejności korzysta ze słownika kodów (chroni przed brakiem `commonName`
/// lub wieloznacznością `placeName`, np. `"New York"` dla `NYR` i `NYI`), a w razie
/// nieznanego kodu składa `place_name` i `common_name` z normalizacją aliasów.
pub fn resolve_nhl_team_name(
    team_code: &str,
    place_name: Option<&str>,
    common_name: Option<&str>,
) -> Option<String> {
    if let Some(canonical) = find_nhl_team_name_by_code(team_code) {
        return Some(canonical.to_string());
    }

    let cleaned_place = place_name.map(str::trim).filter(|value| !value.is_empty());
    let cleaned_common = common_name.map(str::trim).filter(|value| !value.is_empty());

    let combined = match (cleaned_place, cleaned_common) {
        (Some(place), Some(common))
            if common
                .to_ascii_lowercase()
                .starts_with(&place.to_ascii_lowercase()) =>
        {
            common.to_string()
        }
        (Some(place), Some(common)) => format!("{place} {common}"),
        (Some(place), None) => place.to_string(),
        (None, Some(common)) => common.to_string(),
        (None, None) => return None,
    };

    Some(normalize_nhl_team_name(&combined).to_string())
}
