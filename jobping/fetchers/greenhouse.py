"""Adapter for companies whose jobs are on Greenhouse (Wiz, AppsFlyer, JFrog, ...).

Uses Greenhouse's OFFICIAL public job-board API, made for exactly this:
    GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs
One request returns ALL of a company's jobs (no paging). Greenhouse has no
Israel filter, so we keep only jobs whose location is in Israel.
Research: docs/research/companies-phase2.md.
"""

import time
from collections.abc import Callable
from datetime import datetime, timezone

import httpx

from jobping.fetchers.base import Fetcher, FetchError
from jobping.fetchers.client import request_with_retry
from jobping.locations import is_in_israel
from jobping.models import JobPosting

API_URL = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"


class GreenhouseFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        board: str,                         # the company's board token, e.g. "wizinc"
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        self._client = client
        self._url = API_URL.format(board=board)
        self._sleep = sleep

    def fetch(self) -> list[JobPosting]:
        response = request_with_retry(self._client, "GET", self._url, sleep=self._sleep)
        try:
            data = response.json()
        except ValueError as error:
            raise FetchError(f"{self.company}: response is not JSON") from error

        # Fail loudly if the format changed (FR-8).
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise FetchError(f"{self.company}: unexpected response (no 'jobs' list)")

        jobs: dict[str, JobPosting] = {}
        for posting in data["jobs"]:
            location = (posting.get("location") or {}).get("name", "")
            if is_in_israel(location):
                job = self._to_job(posting, location)
                jobs[job.external_id] = job
        return list(jobs.values())

    def _to_job(self, posting: dict, location: str) -> JobPosting:
        """Convert one Greenhouse job into our shared JobPosting format."""
        try:
            external_id = str(posting["id"])
            title = posting["title"]
            url = posting["absolute_url"]
        except KeyError as error:
            raise FetchError(f"{self.company}: job is missing field {error}") from error

        return JobPosting(
            company=self.company,
            external_id=external_id,
            title=title,
            location=location,
            url=url,
            posted_at=_parse_time(posting.get("first_published")),
        )


def _parse_time(text: str | None) -> datetime | None:
    """'2026-11-06T10:52:02-05:00' → datetime in UTC. Missing or unreadable → None."""
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:   # no timezone given: can't know the real time
        return None
    return moment.astimezone(timezone.utc)
