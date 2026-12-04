"""Adapter for Amazon, which runs its own careers site (amazon.jobs).

Amazon's search page loads its results from a JSON endpoint that anyone can call:
    GET https://www.amazon.jobs/en/search.json?normalized_country_code[]=ISR
        &result_limit=100&offset=0&sort=recent
    → {"error": null, "hits": 156, "jobs": [...]}
Pages of up to 100 (offset=0, 100, ...). Not an official API, so a format change
fails loudly (FetchError) and JobPing emails a PROBLEM.
robots.txt allows it (only /internal pages are disallowed).
Research: docs/research/companies-phase2.md, pass 9.
"""

import time
from collections.abc import Callable
from datetime import datetime, timezone

import httpx

from jobping.fetchers.base import Fetcher, FetchError, required
from jobping.fetchers.client import request_with_retry
from jobping.models import JobPosting

SEARCH_URL = "https://www.amazon.jobs/en/search.json"
SITE = "https://www.amazon.jobs"
PAGE_SIZE = 100      # the most Amazon returns per request
MAX_JOBS = 2000      # safety stop, so a bug can never loop forever
PAGE_DELAY = 2.0     # seconds before every request after the first, to be polite (NFR-2)


class AmazonFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        country: str = "ISR",                 # Amazon's 3-letter country code for Israel
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        self._client = client
        self._country = country
        self._sleep = sleep

    def fetch(self) -> list[JobPosting]:
        postings: list = []
        total = None
        while True:
            data = self._fetch_page(offset=len(postings))
            jobs = data["jobs"]
            if total is None:
                total = data.get("hits") or 0
            postings.extend(jobs)
            if not jobs or len(postings) >= total:
                break
            if len(postings) >= MAX_JOBS:
                raise FetchError(f"{self.company}: more than {MAX_JOBS} jobs, stopping")
            self._sleep(PAGE_DELAY)

        israeli = [p for p in postings if _in_country(p, self._country)]  # double-check the filter
        return self.convert_all(israeli, self._to_job)

    def _fetch_page(self, offset: int) -> dict:
        params = {
            "normalized_country_code[]": self._country,
            "result_limit": PAGE_SIZE,
            "offset": offset,
            "sort": "recent",
        }
        response = request_with_retry(self._client, "GET", SEARCH_URL, params=params, sleep=self._sleep)
        try:
            data = response.json()
        except ValueError as error:
            raise FetchError(f"{self.company}: response is not JSON") from error

        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise FetchError(f"{self.company}: unexpected response (no 'jobs' list)")
        if data.get("error"):
            raise FetchError(f"{self.company}: site returned an error: {data['error']!r:.100}")
        return data

    def _to_job(self, posting: dict) -> JobPosting:
        """Convert one Amazon job into our shared JobPosting format."""
        # e.g. id_icims = "10619929", job_path = "/en/jobs/10619929/data-engineer-intern"
        job_id, title, path = required(posting, "id_icims", "title", "job_path")
        return JobPosting(
            company=self.company,
            external_id=str(job_id),
            title=title.strip(),
            location=posting.get("city") or posting.get("location") or "",
            url=f"{SITE}{path}",
            posted_at=_parse_date(posting.get("posted_date")),
        )


def _in_country(posting, country: str) -> bool:
    return isinstance(posting, dict) and posting.get("country_code") == country


def _parse_date(text: str | None) -> datetime | None:
    """'December  3, 2026' (note: sometimes two spaces) → midnight UTC that day. Unreadable → None."""
    if not text:
        return None
    try:
        day = datetime.strptime(" ".join(text.split()), "%B %d, %Y")
    except ValueError:
        return None
    return day.replace(tzinfo=timezone.utc)
