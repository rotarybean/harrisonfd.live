-- ============================================================
-- harrisonfd.live — migrate_v4.sql (Dec 31 2026 update package)
-- Run as: psql -U dispatch -d dispatch -h localhost -f migrate_v4.sql
-- ============================================================

-- ── Visitor counter rewrite: daily-dedup by salted IP hash ──
-- One row per (CDT date, ip_hash). ip_hash = sha256(VISITOR_SALT + date + X-Real-IP).
-- No cookies, no raw IPs persisted.
CREATE TABLE IF NOT EXISTS visitor_ips (
    visit_date DATE        NOT NULL,
    ip_hash    CHAR(64)    NOT NULL,
    first_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (visit_date, ip_hash)
);

CREATE INDEX IF NOT EXISTS idx_visitor_ips_date ON visitor_ips (visit_date);

-- Backfill "all-time" from the legacy daily counter is not possible
-- (old counter had no dedup), so all-time starts fresh at rollout.
-- Legacy visitor_counts is kept for history but no longer written.
-- To drop it later (optional, after rollout is stable):
--   DROP VIEW IF EXISTS ...; DROP TABLE IF EXISTS visitor_counts CASCADE;

-- ── Correction rate-limit log: per (CDT date, ip_hash) ──
-- Max 5 corrections per ip_hash per day (enforced in webui.py).
CREATE TABLE IF NOT EXISTS correction_log (
    id              SERIAL PRIMARY KEY,
    visit_date      DATE    NOT NULL,
    ip_hash         CHAR(64) NOT NULL,
    transmission_id INTEGER REFERENCES transmissions(id) ON DELETE CASCADE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_correction_log_date_ip ON correction_log (visit_date, ip_hash);