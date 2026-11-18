-- JobPing database schema, version 2 (the full, latest schema, used for NEW databases).
-- Older databases are upgraded step by step by the files in migrations/.
-- Design and reasoning: docs/data-model.md and ADR-002.
--
-- SQLite notes:
--   * Times are ISO-8601 UTC text, e.g. '2026-11-18T09:15:00Z' (sorts correctly as text).
--   * Booleans are 0 / 1.
--   * "INTEGER PRIMARY KEY" = an ID that SQLite numbers automatically (1, 2, 3...).

-- Every job posting JobPing has ever seen.
CREATE TABLE jobs (
    id            INTEGER PRIMARY KEY,
    company       TEXT    NOT NULL,
    external_id   TEXT    NOT NULL,
    title         TEXT    NOT NULL,
    location      TEXT    NOT NULL,
    url           TEXT    NOT NULL,
    posted_at     TEXT,                       -- NULL when the site gives no date (Workday)
    first_seen_at TEXT    NOT NULL,           -- set once, never changed
    last_seen_at  TEXT    NOT NULL,           -- updated on every run that still sees the job
    is_relevant   INTEGER NOT NULL CHECK (is_relevant IN (0, 1)),

    UNIQUE (company, external_id)             -- one row per real job (FR-6)
);

-- Every email JobPing intends to send (job / summary / health / recovered).
CREATE TABLE alerts (
    id         INTEGER PRIMARY KEY,
    kind       TEXT    NOT NULL CHECK (kind IN ('job', 'summary', 'health', 'recovered')),
    job_id     INTEGER REFERENCES jobs (id),  -- only for kind = 'job'
    company    TEXT    NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'sent', 'failed')),
    attempts   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL,
    sent_at    TEXT,
    last_error TEXT,

    CHECK (kind <> 'job' OR job_id IS NOT NULL)   -- a job alert must point at a job
);

-- At most one job alert per job (FR-6). "Partial" index: only rows WHERE kind = 'job'.
CREATE UNIQUE INDEX alerts_one_per_job ON alerts (job_id) WHERE kind = 'job';

-- Fast lookup of alerts still to send.
CREATE INDEX alerts_by_status ON alerts (status);

-- One row per fetch attempt per company (used for FR-7 and FR-8).
CREATE TABLE runs (
    id            INTEGER PRIMARY KEY,
    company       TEXT    NOT NULL,
    kind          TEXT    NOT NULL CHECK (kind IN ('regular', 'full_scan')),
    started_at    TEXT    NOT NULL,
    finished_at   TEXT,
    status        TEXT    NOT NULL CHECK (status IN ('running', 'ok', 'failed')),
    jobs_fetched  INTEGER,
    new_jobs      INTEGER,
    error_message TEXT
);

-- Fast "latest runs for company X".
CREATE INDEX runs_by_company_time ON runs (company, started_at);
