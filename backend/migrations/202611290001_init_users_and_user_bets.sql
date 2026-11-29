-- ============================================================
-- MIGRACJA 5: KONTA UŻYTKOWNIKÓW, UNIEWAŻNIONE TOKENY I ZAKŁADY
-- ============================================================

-- 1. Ludzcy użytkownicy (typerzy i administratorzy)
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(40) NOT NULL,
    email VARCHAR(255) NOT NULL,
    password_hash TEXT NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'USER' CHECK (role IN ('USER', 'ADMIN')),
    token_version INT NOT NULL DEFAULT 0,

    initial_bankroll DECIMAL(12,2) NOT NULL DEFAULT 1000.00 CHECK (initial_bankroll > 0.00),
    current_bankroll DECIMAL(12,2) NOT NULL DEFAULT 1000.00 CHECK (current_bankroll >= 0.00),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at TIMESTAMPTZ
);

-- Unikalność bez rozróżniania wielkości liter przy zachowaniu oryginalnej pisowni username
CREATE UNIQUE INDEX idx_users_username_lower ON users (LOWER(username));
CREATE UNIQUE INDEX idx_users_email_lower ON users (LOWER(email));

-- 2. Lista dezaktywowanych tokenów JWT (wylogowanie po stronie serwera)
CREATE TABLE revoked_tokens (
    jti VARCHAR(64) PRIMARY KEY,
    user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_revoked_tokens_expires_at ON revoked_tokens(expires_at);
CREATE INDEX idx_revoked_tokens_user_id ON revoked_tokens(user_id);

-- 3. Zakłady postawione przez ludzkich typerów przez REST API
CREATE TABLE user_bets (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    match_id INT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,

    bet_selection VARCHAR(10) NOT NULL CHECK (bet_selection IN ('HOME', 'DRAW', 'AWAY')),
    stake DECIMAL(10,2) NOT NULL CHECK (stake > 0.00),
    odds_taken DECIMAL(6,2) NOT NULL CHECK (odds_taken > 1.00),
    expected_value DECIMAL(6,4),

    status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'WON', 'LOST', 'VOID')),
    profit_loss DECIMAL(10,2) NOT NULL DEFAULT 0.00,

    note TEXT,
    placed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    settled_at TIMESTAMPTZ,

    -- Maksymalnie 1 zakład danego użytkownika na ten sam mecz
    UNIQUE (user_id, match_id)
);

CREATE INDEX idx_user_bets_status_match ON user_bets(status, match_id);
CREATE INDEX idx_user_bets_user_id_placed ON user_bets(user_id, placed_at DESC);
