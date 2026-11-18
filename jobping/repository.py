"""The ONLY part of JobPing that talks to the database (ADR-002).

Everything else calls these methods and never writes SQL. If we ever move
from SQLite to PostgreSQL, only this file (and schema.sql) changes.
"""

import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from jobping.models import Alert, JobPosting, Run

SCHEMA_FILE = Path(__file__).with_name("schema.sql")
MIGRATIONS_DIR = Path(__file__).with_name("migrations")
# The latest schema version. To change the schema: update schema.sql (for new databases)
# AND add migrations/00N_<name>.sql (to upgrade existing ones), then bump this number.
SCHEMA_VERSION = 2
MAX_SEND_ATTEMPTS = 5    # after this many failed sends, an alert is marked 'failed'


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_text(moment: datetime | None) -> str | None:
    """datetime → '2026-11-18T09:15:00Z' (how we store times in SQLite)."""
    if moment is None:
        return None
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _from_text(text: str | None) -> datetime | None:
    """'2026-11-18T09:15:00Z' → datetime (with UTC timezone)."""
    if text is None:
        return None
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class Repository:
    def __init__(self, path: str | Path, clock: Callable[[], datetime] = utc_now) -> None:
        """Open (or create) the database. Use ":memory:" for a temporary one (tests)."""
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row             # rows behave like dicts: row["title"]
        self._conn.execute("PRAGMA foreign_keys = ON")   # SQLite has them OFF by default!
        self._clock = clock
        self._create_or_check_schema()

    # --- Opening and closing --------------------------------------------------

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Repository":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _create_or_check_schema(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"database is version {version}, code only knows {SCHEMA_VERSION}")

        if version == 0:
            # Brand-new empty database: create the latest schema directly.
            self._run_script(SCHEMA_FILE, SCHEMA_VERSION)
            return

        # Older database: upgrade one version at a time (1 → 2 → ...), keeping all data.
        for target in range(version + 1, SCHEMA_VERSION + 1):
            (migration,) = MIGRATIONS_DIR.glob(f"{target:03d}_*.sql")   # exactly one file
            self._run_script(migration, target)

    def _run_script(self, script_file: Path, new_version: int) -> None:
        """Run a SQL file and set the new version, in ONE transaction: all or nothing,
        so a crash can never leave a half-created or half-upgraded database."""
        script = script_file.read_text(encoding="utf-8")
        try:
            self._conn.executescript(
                f"BEGIN;\n{script}\nPRAGMA user_version = {new_version};\nCOMMIT;"
            )
        except sqlite3.Error:
            self._conn.rollback()
            raise

    def _now(self) -> str:
        return _to_text(self._clock())

    # --- Runs (FR-7, FR-8) ------------------------------------------------------

    def start_run(self, company: str, kind: str = "regular") -> int:
        """Record that a fetch started. Returns the new run's ID."""
        with self._conn:
            cursor = self._conn.execute(
                "INSERT INTO runs (company, kind, started_at, status) VALUES (?, ?, ?, 'running')",
                (company, kind, self._now()),
            )
        return cursor.lastrowid

    def finish_run(self, run_id: int, *, jobs_fetched: int, new_jobs: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE runs SET status = 'ok', finished_at = ?, jobs_fetched = ?, new_jobs = ?"
                " WHERE id = ?",
                (self._now(), jobs_fetched, new_jobs, run_id),
            )

    def fail_run(self, run_id: int, error: str) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE runs SET status = 'failed', finished_at = ?, error_message = ? WHERE id = ?",
                (self._now(), error, run_id),
            )

    def has_successful_run(self, company: str) -> bool:
        """False on the company's very first run → send a summary, not single alerts (FR-7)."""
        row = self._conn.execute(
            "SELECT 1 FROM runs WHERE company = ? AND status = 'ok' LIMIT 1", (company,)
        ).fetchone()
        return row is not None

    def recent_runs(self, company: str, kind: str = "regular", limit: int = 3) -> list[Run]:
        """The latest runs, newest first (for the 'site is broken' check, FR-8)."""
        rows = self._conn.execute(
            "SELECT * FROM runs WHERE company = ? AND kind = ?"
            " ORDER BY started_at DESC, id DESC LIMIT ?",
            (company, kind, limit),
        ).fetchall()
        return [
            Run(
                id=row["id"],
                company=row["company"],
                kind=row["kind"],
                status=row["status"],
                started_at=_from_text(row["started_at"]),
                jobs_fetched=row["jobs_fetched"],
                error_message=row["error_message"],
            )
            for row in rows
        ]

    # --- Jobs (FR-4) ------------------------------------------------------------

    def save_job(self, job: JobPosting, *, is_relevant: bool, create_alert: bool) -> bool:
        """Save a job. Returns True if it is NEW (never seen before).

        New job  → inserted (+ a pending alert if create_alert), in ONE transaction.
        Old job  → only last_seen_at is updated.
        """
        now = self._now()
        with self._conn:   # one transaction: everything below is saved together, or nothing
            cursor = self._conn.execute(
                "INSERT INTO jobs (company, external_id, title, location, url, posted_at,"
                "                  first_seen_at, last_seen_at, is_relevant)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (company, external_id) DO NOTHING",
                (job.company, job.external_id, job.title, job.location, job.url,
                 _to_text(job.posted_at), now, now, int(is_relevant)),
            )
            if cursor.rowcount == 0:     # nothing inserted → we've seen this job before
                self._conn.execute(
                    "UPDATE jobs SET last_seen_at = ? WHERE company = ? AND external_id = ?",
                    (now, job.company, job.external_id),
                )
                return False

            if create_alert:
                self._conn.execute(
                    "INSERT INTO alerts (kind, job_id, company, created_at) VALUES ('job', ?, ?, ?)",
                    (cursor.lastrowid, job.company, now),
                )
            return True

    def relevant_jobs(self, company: str) -> list[JobPosting]:
        """All relevant jobs of a company, oldest first (for the first-run summary email)."""
        rows = self._conn.execute(
            "SELECT * FROM jobs WHERE company = ? AND is_relevant = 1 ORDER BY first_seen_at, id",
            (company,),
        ).fetchall()
        return [self._row_to_job(row) for row in rows]

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> JobPosting:
        return JobPosting(
            company=row["company"],
            external_id=row["external_id"],
            title=row["title"],
            location=row["location"],
            url=row["url"],
            posted_at=_from_text(row["posted_at"]),
        )

    # --- Alerts (FR-5, FR-6) ----------------------------------------------------

    def last_status_alert(self, company: str) -> str | None:
        """The newest 'health' or 'recovered' alert kind for a company, or None.

        'health' = a problem was reported and not yet resolved.
        """
        row = self._conn.execute(
            "SELECT kind FROM alerts WHERE company = ? AND kind IN ('health', 'recovered')"
            " ORDER BY created_at DESC, id DESC LIMIT 1",
            (company,),
        ).fetchone()
        return row["kind"] if row else None

    def add_alert(self, kind: str, company: str) -> int:
        """Create a 'summary', 'health' or 'recovered' alert (job alerts are made by save_job)."""
        with self._conn:
            cursor = self._conn.execute(
                "INSERT INTO alerts (kind, company, created_at) VALUES (?, ?, ?)",
                (kind, company, self._now()),
            )
        return cursor.lastrowid

    def pending_alerts(self) -> list[Alert]:
        """Every alert not sent yet, including ones left over from earlier runs."""
        rows = self._conn.execute(
            "SELECT alerts.id AS alert_id, alerts.kind, alerts.company AS alert_company,"
            "       alerts.attempts, jobs.*"
            " FROM alerts LEFT JOIN jobs ON jobs.id = alerts.job_id"
            " WHERE alerts.status = 'pending'"
            " ORDER BY alerts.created_at, alerts.id"
        ).fetchall()
        return [
            Alert(
                id=row["alert_id"],
                kind=row["kind"],
                company=row["alert_company"],
                attempts=row["attempts"],
                job=self._row_to_job(row) if row["external_id"] is not None else None,
            )
            for row in rows
        ]

    def mark_alert_sent(self, alert_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE alerts SET status = 'sent', sent_at = ? WHERE id = ?",
                (self._now(), alert_id),
            )

    def mark_alert_failed(self, alert_id: int, error: str) -> None:
        """Count a failed send. Stays 'pending' (retried next run) until MAX_SEND_ATTEMPTS."""
        with self._conn:
            self._conn.execute(
                "UPDATE alerts SET attempts = attempts + 1, last_error = ?,"
                "  status = CASE WHEN attempts + 1 >= ? THEN 'failed' ELSE 'pending' END"
                " WHERE id = ?",
                (error, MAX_SEND_ATTEMPTS, alert_id),
            )
