-- Crypto Lie Detector schema (PostgreSQL).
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
                         'native_balance', 'spl_total_supply', 'spl_balance', 'tvl_usd')),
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
