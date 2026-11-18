"""The one shared job format that every fetcher converts its site's data into.

See ADR-001 §3.2 (normalization). The rest of JobPing (relevance filter,
database, email) only ever sees JobPosting, never a site's raw JSON.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class JobPosting:
    company: str        # config key, e.g. "intel"
    external_id: str    # the site's own job ID, e.g. "JR0281401"
    title: str          # e.g. "Software Engineering Student"
    location: str       # e.g. "Israel, Haifa"
    url: str            # direct link to the job page
    posted_at: datetime | None = None  # real posting time, if the site gives one

    def __post_init__(self) -> None:
        # All times must carry a timezone (data model D4: store UTC).
        # A time without one is ambiguous, so we refuse it early.
        if self.posted_at is not None and self.posted_at.tzinfo is None:
            raise ValueError("posted_at must be timezone-aware (use UTC)")


@dataclass(frozen=True)
class Alert:
    """One email waiting to be sent (a row of the `alerts` table)."""

    id: int
    kind: str                  # "job", "summary" or "health"
    company: str
    attempts: int              # how many times sending already failed
    job: JobPosting | None     # the job, only when kind == "job"


@dataclass(frozen=True)
class Run:
    """One fetch attempt for one company (a row of the `runs` table)."""

    id: int
    company: str
    kind: str                  # "regular" or "full_scan"
    status: str                # "running", "ok" or "failed"
    started_at: datetime
    jobs_fetched: int | None
    error_message: str | None
