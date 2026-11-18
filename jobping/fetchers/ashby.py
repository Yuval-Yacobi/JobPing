"""Adapter for companies whose jobs are on Ashby (Monday.com, ...).

Uses Ashby's OFFICIAL public job-board API:
    GET https://api.ashbyhq.com/posting-api/job-board/{board}
One request returns ALL of a company's jobs. Each job has a postal address
with a country ("Israel"), plus location names as a fallback.
Research: docs/research/companies-phase2.md.
"""

import time
from collections.abc import Callable

import httpx

from jobping.fetchers.base import Fetcher, FetchError, parse_iso_time, required
from jobping.fetchers.client import request_with_retry
from jobping.locations import is_in_israel
from jobping.models import JobPosting

API_URL = "https://api.ashbyhq.com/posting-api/job-board/{board}"


class AshbyFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        board: str,                         # the company's board name, e.g. "monday.com"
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

        # isListed = false means the company hid the job from its public board.
        israeli = [j for j in data["jobs"] if _in_israel(j) and j.get("isListed", True)]
        return self.convert_all(israeli, self._to_job)

    def _to_job(self, job: dict) -> JobPosting:
        """Convert one Ashby job into our shared JobPosting format."""
        job_id, title, url = required(job, "id", "title", "jobUrl")
        return JobPosting(
            company=self.company,
            external_id=job_id,                 # a UUID
            title=title,
            location=job.get("location") or "",
            url=url,
            posted_at=parse_iso_time(job.get("publishedAt")),
        )


def _in_israel(job) -> bool:
    """The postal address says Israel, or the main / any secondary location is in Israel."""
    if not isinstance(job, dict):
        return False
    postal = (job.get("address") or {}).get("postalAddress") or {}
    if postal.get("addressCountry") in ("Israel", "IL", "ISR"):
        return True
    places = [job.get("location") or ""]
    places += [(s or {}).get("location") or "" for s in job.get("secondaryLocations") or []]
    return any(is_in_israel(place) for place in places)
