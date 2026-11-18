-- Migration to version 2: allow a 'recovered' alert ("a site is working again").
--
-- SQLite cannot change a CHECK rule of an existing table, so the standard way is:
-- create a new table with the new rule, copy the rows, drop the old one, rename.
-- The repository runs this whole file inside ONE transaction: all or nothing.

CREATE TABLE alerts_new (
    id         INTEGER PRIMARY KEY,
    kind       TEXT    NOT NULL CHECK (kind IN ('job', 'summary', 'health', 'recovered')),
    job_id     INTEGER REFERENCES jobs (id),
    company    TEXT    NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending', 'sent', 'failed')),
    attempts   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL,
    sent_at    TEXT,
    last_error TEXT,

    CHECK (kind <> 'job' OR job_id IS NOT NULL)
);

INSERT INTO alerts_new (id, kind, job_id, company, status, attempts, created_at, sent_at, last_error)
SELECT id, kind, job_id, company, status, attempts, created_at, sent_at, last_error FROM alerts;

DROP TABLE alerts;   -- its indexes are dropped with it
ALTER TABLE alerts_new RENAME TO alerts;

CREATE UNIQUE INDEX alerts_one_per_job ON alerts (job_id) WHERE kind = 'job';
CREATE INDEX alerts_by_status ON alerts (status);
