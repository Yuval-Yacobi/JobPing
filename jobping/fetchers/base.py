"""What every fetcher must look like (ADR-001 §3.1, Strategy pattern), plus helpers they share."""

import logging
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime, timezone

from jobping.models import JobPosting

log = logging.getLogger("jobping")

# If more than this share of postings can't be read, the site's format probably changed.
MAX_BAD_SHARE = 0.5


class FetchError(Exception):
    """A site could not be fetched, or it returned data we don't understand."""


class Fetcher(ABC):
    """Base class for one platform adapter (Workday, Greenhouse, ...).

    Each subclass knows how to talk to ONE platform and converts the
    platform's data into JobPosting objects. The rest of JobPing only
    calls fetch() and never needs to know which platform it is.
    """

    def __init__(self, company: str) -> None:
        self.company = company  # config key, e.g. "intel"

    @abstractmethod
    def fetch(self) -> list[JobPosting]:
        """Return all current job postings. Raise FetchError on failure."""

    def convert_all(self, postings: list, convert: Callable[[dict], JobPosting]) -> list[JobPosting]:
        """Convert a site's raw postings into JobPostings (no duplicates).

        Strict about structure, tolerant about individual records:
          - a FEW unreadable postings are skipped and logged (e.g. NVIDIA once sent
            one job with only an ID, which used to make all of NVIDIA fail);
          - if MORE THAN HALF are unreadable, the format probably changed, so the
            whole fetch fails loudly (FR-8).
        """
        jobs: dict[str, JobPosting] = {}
        problems: list[str] = []
        for posting in postings:
            try:
                job = convert(posting)
            except FetchError as error:
                problems.append(str(error))
                continue
            jobs[job.external_id] = job

        if problems and len(problems) > len(postings) * MAX_BAD_SHARE:
            raise FetchError(
                f"{self.company}: {len(problems)} of {len(postings)} postings unreadable "
                f"(format changed?). First problem: {problems[0]}"
            )
        for problem in problems:
            log.warning("skipped an unreadable posting: %s", problem)
        return list(jobs.values())


def required(posting, *fields: str) -> tuple:
    """Read required fields from a raw posting, or raise FetchError naming the missing one."""
    if not isinstance(posting, dict):
        raise FetchError(f"posting is not an object: {posting!r:.60}")
    missing = [name for name in fields if posting.get(name) in (None, "")]
    if missing:
        raise FetchError(f"posting is missing field '{missing[0]}': {posting!r:.80}")
    return tuple(posting[name] for name in fields)


def parse_iso_time(text: str | None) -> datetime | None:
    """'2026-11-06T10:52:02-05:00' → datetime in UTC. Missing, unreadable or no timezone → None."""
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:   # no timezone given: can't know the real time
        return None
    return moment.astimezone(timezone.utc)
