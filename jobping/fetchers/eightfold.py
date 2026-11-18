"""Adapter for companies whose careers site runs on Eightfold (Amdocs, Microsoft, Qualcomm).

    GET https://{host}/api/pcsx/search?domain={domain}&query=&location=Israel&start=0
Pages of 10. The answer has its own "status" INSIDE the JSON body.
Research: docs/research/careers-sites.md §2, docs/research/companies-phase2.md.
"""

import time
from collections.abc import Callable
from datetime import datetime, timezone

import httpx

from jobping.fetchers.base import Fetcher, FetchError
from jobping.fetchers.client import request_with_retry
from jobping.locations import is_in_israel
from jobping.models import JobPosting

MAX_JOBS = 2000      # safety stop, so a bug can never loop forever
PAGE_DELAY = 1.0     # seconds between pages, to be polite (NFR-2)


class EightfoldFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        host: str,                 # e.g. "jobs.amdocs.com"
        domain: str,               # which company's board, e.g. "amdocs.com"
        location: str = "Israel",
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        self._client = client
        self._host = host
        self._domain = domain
        self._location = location
        self._sleep = sleep

    def fetch(self) -> list[JobPosting]:
        jobs: dict[str, JobPosting] = {}   # keyed by job ID, so no duplicates
        start = 0
        total = None

        while True:
            data = self._fetch_page(start)
            positions = data["positions"]
            if total is None:
                total = data.get("count") or 0

            for position in positions:
                # Double-check the site's own location filter, which is a free-text search.
                if _in_israel(position):
                    job = self._to_job(position)
                    jobs[job.external_id] = job

            start += len(positions)
            if not positions or start >= total:
                break
            if start >= MAX_JOBS:
                raise FetchError(f"{self.company}: more than {MAX_JOBS} jobs, stopping")
            self._sleep(PAGE_DELAY)

        return list(jobs.values())

    def _fetch_page(self, start: int) -> dict:
        params = {"domain": self._domain, "query": "", "location": self._location, "start": start}
        response = request_with_retry(
            self._client, "GET", f"https://{self._host}/api/pcsx/search",
            params=params, sleep=self._sleep,
        )
        try:
            body = response.json()
        except ValueError as error:
            raise FetchError(f"{self.company}: response is not JSON") from error

        # Eightfold reports errors INSIDE the body, even when HTTP says 200.
        if not isinstance(body, dict) or body.get("status") != 200:
            message = (body.get("error") or {}).get("message") if isinstance(body, dict) else ""
            raise FetchError(f"{self.company}: site returned an error: {message or body!r:.100}")
        data = body.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("positions"), list):
            raise FetchError(f"{self.company}: unexpected response (no 'positions' list)")
        return data

    def _to_job(self, position: dict) -> JobPosting:
        """Convert one Eightfold position into our shared JobPosting format."""
        try:
            title = position["name"]
            path = position["positionUrl"]          # e.g. "/careers/job/563431015237409"
        except KeyError as error:
            raise FetchError(f"{self.company}: position is missing field {error}") from error

        # Prefer the company's own job ID (shown to candidates); fall back to Eightfold's.
        external_id = str(position.get("atsJobId") or position.get("displayJobId") or position["id"])
        posted = position.get("postedTs")

        return JobPosting(
            company=self.company,
            external_id=external_id,
            title=title,
            location="; ".join(position.get("locations") or []),
            url=f"https://{self._host}{path}",
            posted_at=datetime.fromtimestamp(posted, timezone.utc) if posted else None,
        )


def _in_israel(position: dict) -> bool:
    """True if the position is in Israel: country code "IL", or an Israeli place name."""
    standardized = position.get("standardizedLocations") or []
    if any(s == "IL" or s.endswith(", IL") for s in standardized):
        return True
    return any(is_in_israel(text) for text in position.get("locations") or [])
