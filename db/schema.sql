-- Crypto Claim Check schema (PostgreSQL).
-- Run once: python scripts/init_db.py  (or paste into your database console).
-- Safe to run again: every statement uses IF NOT EXISTS.

CREATE TABLE IF NOT EXISTS claims (
    id               BIGSERIAL PRIMARY KEY,
    slug             TEXT NOT NULL UNIQUE,
    project_name     TEXT NOT NULL,
    claim_quote      TEXT NOT NULL,
    source_url       TEXT NOT NULL,
    claim_date       TEXT NOT NULL,                 -- YYYY-MM-DD, the day the project made the claim
    metric           TEXT NOT NULL DEFAULT 'manual'
                     CONSTRAINT claims_metric_check CHECK (metric IN (
                         'manual', 'erc20_total_supply', 'erc20_balance', 'erc20_cap',
                         'native_balance', 'spl_total_supply', 'spl_balance', 'tvl_usd',
                         'fees_usd', 'revenue_usd', 'dex_volume_usd', 'listed_circulating')),
    metric_ref       TEXT,                          -- extra reference for a metric, for example a protocol name for TVL
    metric_label     TEXT NOT NULL,                 -- plain words, for example "Tokens held in treasury"
    metric_unit      TEXT NOT NULL DEFAULT '',
    claimed_value    DOUBLE PRECISION,
    claim_bound      TEXT NOT NULL DEFAULT 'about'  -- 'at_least' for "over X", 'at_most' for "capped at X"
                     CHECK (claim_bound IN ('about', 'at_least', 'at_most')),
    chain            TEXT NOT NULL,
    token_address    TEXT,
    holder_address   TEXT,
    method           TEXT NOT NULL DEFAULT '',
    measured_value   DOUBLE PRECISION,
    measured_at      TEXT,
    force_cannot_verify BOOLEAN NOT NULL DEFAULT FALSE,
    verdict          TEXT NOT NULL DEFAULT 'cannot_verify'
                     CHECK (verdict IN ('matches', 'partly_matches', 'does_not_match', 'cannot_verify')),
    deviation_pct    DOUBLE PRECISION,
    confidence       TEXT CHECK (confidence IS NULL OR confidence IN ('high', 'medium', 'low')),
    verdict_summary  TEXT NOT NULL DEFAULT '',
    evidence_links   TEXT NOT NULL DEFAULT '[]',    -- JSON array of https links
    reply_status     TEXT NOT NULL DEFAULT 'not_contacted'
                     CHECK (reply_status IN ('not_contacted', 'awaiting_reply', 'replied', 'no_reply')),
    contacted_on     TEXT,
    reply_deadline   TEXT,
    project_reply    TEXT NOT NULL DEFAULT '',
    approved         BOOLEAN NOT NULL DEFAULT FALSE,
    preapproved      BOOLEAN NOT NULL DEFAULT FALSE, -- approved by the reviewer, goes public when the reply window ends
    rejected         BOOLEAN NOT NULL DEFAULT FALSE, -- kept so the automatic finder never adds it again
    origin           TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'auto')),
    hidden           BOOLEAN NOT NULL DEFAULT FALSE, -- taken off the public site after a correction request
    auto_published   BOOLEAN NOT NULL DEFAULT FALSE, -- went public by itself after passing every automatic check
    hold_reason      TEXT NOT NULL DEFAULT '',      -- why an automatic claim was kept private
    confirm_value    DOUBLE PRECISION,              -- second reading, taken on a later day
    confirm_at       TEXT,
    approved_at      TEXT,
    is_demo          BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_claims_public ON claims (approved, claim_date);

CREATE TABLE IF NOT EXISTS audit_log (
    id          BIGSERIAL PRIMARY KEY,
    claim_id    BIGINT NOT NULL,
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_claim ON audit_log (claim_id);

-- Verified-supply board: tokens whose contract supply matches what two listings show.
-- Replaced as a whole by every daily run.
CREATE TABLE IF NOT EXISTS supply_checks (
    id              BIGSERIAL PRIMARY KEY,
    symbol          TEXT NOT NULL,
    name            TEXT NOT NULL,
    chain           TEXT NOT NULL,
    token_address   TEXT NOT NULL,
    listed_max      DOUBLE PRECISION,
    listed_total    DOUBLE PRECISION,
    contract_supply DOUBLE PRECISION NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('within_max', 'matches_total')),
    links           TEXT NOT NULL DEFAULT '[]',
    contracts       TEXT NOT NULL DEFAULT '[]',    -- JSON: [{"chain", "address", "link"}]
    checked_on      TEXT NOT NULL,
    market          TEXT NOT NULL DEFAULT '{}'     -- JSON: rank, price, market cap and supply on that day
);

-- Token watch: what each token contract can do, read from the chain. Replaced by every daily run.
CREATE TABLE IF NOT EXISTS token_watch (
    id                 BIGSERIAL PRIMARY KEY,
    symbol             TEXT NOT NULL,
    name               TEXT NOT NULL,
    chain              TEXT NOT NULL,
    token_address      TEXT NOT NULL,
    can_mint           BOOLEAN NOT NULL DEFAULT FALSE,
    can_pause          BOOLEAN NOT NULL DEFAULT FALSE,
    can_block          BOOLEAN NOT NULL DEFAULT FALSE,
    upgradeable        BOOLEAN NOT NULL DEFAULT FALSE,
    controller         TEXT NOT NULL DEFAULT 'unknown' CHECK (controller IN ('none', 'wallet', 'contract', 'unknown')),
    controller_address TEXT NOT NULL DEFAULT '',
    top10_pct          DOUBLE PRECISION,
    link               TEXT NOT NULL DEFAULT '',
    checked_on         TEXT NOT NULL,
    market             TEXT NOT NULL DEFAULT '{}',
    top_holders        TEXT NOT NULL DEFAULT '[]',
    holders_as_of      TEXT NOT NULL DEFAULT '',
    holders_block      BIGINT,
    holders_note       TEXT NOT NULL DEFAULT ''
);

-- Counts from the latest daily run, shown on the home page. No names, only numbers.
CREATE TABLE IF NOT EXISTS run_summary (
    day     TEXT PRIMARY KEY,
    counts  TEXT NOT NULL
);

-- Correction, reply and takedown requests sent from the public site.
-- Never shown publicly. The email is only used to answer the request.
CREATE TABLE IF NOT EXISTS correction_requests (
    id          BIGSERIAL PRIMARY KEY,
    claim_id    BIGINT,                         -- empty for a request about another page, such as a token profile
    page        TEXT NOT NULL DEFAULT '',       -- the page the request was sent from, for example #/token/ethereum/0x...
    kind        TEXT NOT NULL CHECK (kind IN ('correction', 'takedown', 'reply')),
    relation    TEXT NOT NULL CHECK (relation IN ('project', 'other')),
    name        TEXT NOT NULL,
    email       TEXT NOT NULL,
    message     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at  TEXT NOT NULL,
    closed_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_corrections_claim ON correction_requests (claim_id, status);
