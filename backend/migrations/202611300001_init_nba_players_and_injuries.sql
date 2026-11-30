-- ============================================================
-- MIGRACJA 6: STATYSTYKI ZAWODNIKÓW NBA I RAPORT KONTUZJI
-- ============================================================

-- 1. Sezonowe statystyki zaawansowane zawodników NBA (`stats.nba.com/stats/leaguedashplayerstats`)
CREATE TABLE nba_player_season_stats (
    id SERIAL PRIMARY KEY,
    season VARCHAR(20) NOT NULL, -- pełny format, np. '2026-2027'
    nba_player_id BIGINT NOT NULL,
    player_name VARCHAR(120) NOT NULL,
    team_short_code VARCHAR(10) NOT NULL, -- oficjalny 3-literowy kod NBA, np. 'LAL', 'BOS'
    team_participant_id INT REFERENCES participants(id) ON DELETE SET NULL,

    gp INT NOT NULL DEFAULT 0 CHECK (gp >= 0),
    min DOUBLE PRECISION NOT NULL DEFAULT 0.0 CHECK (min >= 0.0),
    off_rating DOUBLE PRECISION,
    def_rating DOUBLE PRECISION,
    net_rating DOUBLE PRECISION,
    pie DOUBLE PRECISION,
    usg_pct DOUBLE PRECISION,

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (season, nba_player_id)
);

CREATE INDEX idx_nba_player_stats_season_team
    ON nba_player_season_stats(season, team_short_code);

CREATE INDEX idx_nba_player_stats_season_pie
    ON nba_player_season_stats(season, pie DESC NULLS LAST);

-- 2. Bieżący snapshot kontuzji i zawieszeń NBA (publiczne API ESPN)
CREATE TABLE nba_player_injuries (
    id SERIAL PRIMARY KEY,
    espn_player_id VARCHAR(64),
    player_name VARCHAR(120) NOT NULL,
    team_short_code VARCHAR(10) NOT NULL, -- znormalizowany 3-literowy kod NBA
    team_name VARCHAR(120) NOT NULL,
    team_participant_id INT REFERENCES participants(id) ON DELETE SET NULL,

    status VARCHAR(40) NOT NULL, -- OUT, SUSPENSION, DOUBTFUL, QUESTIONABLE, DAY_TO_DAY, PROBABLE
    raw_status VARCHAR(64) NOT NULL,
    injury_type VARCHAR(100),
    return_date DATE,
    short_comment TEXT,
    reported_at TIMESTAMPTZ,

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (team_short_code, player_name)
);

CREATE INDEX idx_nba_injuries_team_status
    ON nba_player_injuries(team_short_code, status);

CREATE INDEX idx_nba_injuries_team_name_lower
    ON nba_player_injuries(team_short_code, LOWER(player_name));
