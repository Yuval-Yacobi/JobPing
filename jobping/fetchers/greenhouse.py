"""Adapter for companies whose jobs are on Greenhouse (Wiz, AppsFlyer, JFrog, ...).

Uses Greenhouse's OFFICIAL public job-board API, made for exactly this:
    GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs
One request returns ALL of a company's jobs (no paging). Greenhouse has no
Israel filter, so we keep only jobs whose location is in Israel.
Research: docs/research/companies-phase2.md.
"""

import time
from collections.abc import Callable

import httpx

from jobping.fetchers.base import Fetcher, FetchError, parse_iso_time, required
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

        israeli = [p for p in data["jobs"] if is_in_israel(_location(p))]
        return self.convert_all(israeli, self._to_job)

    def _to_job(self, posting: dict) -> JobPosting:
        """Convert one Greenhouse job into our shared JobPosting format."""
        job_id, title, url = required(posting, "id", "title", "absolute_url")
        return JobPosting(
            company=self.company,
            external_id=str(job_id),
            title=title,
            location=_location(posting),
            url=url,
            posted_at=parse_iso_time(posting.get("first_published")),
        )


def _location(posting) -> str:
    """The job's location name, or "" if it's missing (never crashes)."""
    if not isinstance(posting, dict):
        return ""
    return (posting.get("location") or {}).get("name") or ""
