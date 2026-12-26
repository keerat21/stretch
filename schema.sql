-- Stretch, step 1: users, videos, wallets, stretches and the coin ledger.
-- Bounties and pledges come in step 3. Real money must never touch these tables.

CREATE TABLE users (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username   TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    password_hash TEXT  -- NULL means nobody can log in to this account
);

-- One row per logged-in browser. Logging out deletes the row.
CREATE TABLE sessions (
    token_hash BYTEA PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES users(id),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX sessions_user ON sessions (user_id);

CREATE TABLE videos (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    creator_id    BIGINT NOT NULL REFERENCES users(id),
    title         TEXT NOT NULL,
    -- The file's id on Cloudinary. UNIQUE: one upload cannot be posted twice.
    cloudinary_id TEXT NOT NULL UNIQUE,
    -- Leave out views that came from stretches, or people could buy their own win.
    organic_views BIGINT NOT NULL DEFAULT 0 CHECK (organic_views >= 0),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The balance is a fast copy of the ledger total. The CHECK is a safety net:
-- even buggy code cannot push a wallet below 0 or above 100.
CREATE TABLE wallets (
    user_id BIGINT PRIMARY KEY REFERENCES users(id),
    balance INTEGER NOT NULL DEFAULT 0 CHECK (balance BETWEEN 0 AND 100)
);

CREATE TABLE stretches (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id          BIGINT NOT NULL REFERENCES users(id),
    video_id         BIGINT NOT NULL REFERENCES videos(id),
    coins            INTEGER NOT NULL CHECK (coins BETWEEN 1 AND 10),
    views_at_stretch BIGINT NOT NULL,
    request_key      UUID NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL,
    settles_at       TIMESTAMPTZ NOT NULL,
    -- These three stay NULL until the stretch settles.
    settled_at       TIMESTAMPTZ,
    final_views      BIGINT,
    payout           INTEGER CHECK (payout >= 0),
    -- The same tap sent twice (bad network, double click) counts once.
    UNIQUE (user_id, request_key)
);

CREATE INDEX stretches_user_video ON stretches (user_id, video_id);
CREATE INDEX stretches_due ON stretches (settles_at) WHERE settled_at IS NULL;

-- Every coin movement, forever. Positive = coins in, negative = coins out.
CREATE TABLE ledger_entries (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    BIGINT NOT NULL REFERENCES users(id),
    kind       TEXT NOT NULL CHECK (kind IN ('daily_grant', 'stretch', 'payout')),
    amount     INTEGER NOT NULL,
    stretch_id BIGINT REFERENCES stretches(id),
    grant_date DATE,
    created_at TIMESTAMPTZ NOT NULL,
    CHECK (
        (kind = 'daily_grant' AND amount >= 0 AND grant_date IS NOT NULL AND stretch_id IS NULL)
        OR (kind = 'stretch'  AND amount < 0  AND grant_date IS NULL AND stretch_id IS NOT NULL)
        OR (kind = 'payout'   AND amount >= 0 AND grant_date IS NULL AND stretch_id IS NOT NULL)
    )
);

-- One grant per user per day, one charge and one payout per stretch.
CREATE UNIQUE INDEX one_grant_per_day ON ledger_entries (user_id, grant_date)
    WHERE kind = 'daily_grant';
CREATE UNIQUE INDEX one_entry_per_stretch ON ledger_entries (stretch_id, kind)
    WHERE stretch_id IS NOT NULL;

-- History cannot be rewritten. Fix a mistake by adding an entry, not editing one.
CREATE FUNCTION ledger_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'ledger_entries is append-only';
END $$;

CREATE TRIGGER ledger_no_changes BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION ledger_is_append_only();
