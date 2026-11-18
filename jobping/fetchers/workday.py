"""Adapter for companies whose careers site runs on Workday (Intel, NVIDIA, ...).

API details: docs/research/careers-sites.md §1.
"""

import time
from collections.abc import Callable

import httpx

from jobping.fetchers.base import Fetcher, FetchError, required
from jobping.fetchers.client import request_with_retry
from jobping.models import JobPosting

PAGE_SIZE = 20       # Workday's page size
MAX_JOBS = 2000      # safety stop, so a bug can never loop forever
# Seconds before EVERY Workday request (also between companies). All Workday companies
# share one rate limit, so 1s blocked us (429) with 9 companies; 2.5s is gentler (NFR-2).
PAGE_DELAY = 2.5


class WorkdayFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        host: str,
        tenant: str,
        site: str,
        facets: dict[str, list[str]],
        page_size: int = PAGE_SIZE,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        self._client = client
        self._facets = facets            # filters, e.g. {"locationHierarchy1": [<Israel id>]}
        self._page_size = page_size
        self._sleep = sleep
        self._api_url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
        self._job_base_url = f"https://{host}/{site}"

    def fetch(self) -> list[JobPosting]:
        postings: list = []   # raw postings from all pages
        offset = 0
        total = None

        while True:
            self._sleep(PAGE_DELAY)   # before every request, so companies are spaced out too
            data = self._fetch_page(offset)
            page = data["jobPostings"]

            # Workday quirk: the real "total" is only sent on the FIRST page.
            if total is None:
                total = data.get("total", 0)
            postings.extend(page)

            offset += self._page_size
            if not page or offset >= total:
                break
            if offset >= MAX_JOBS:
                raise FetchError(f"{self.company}: more than {MAX_JOBS} jobs, stopping")

        # Converts all, skips a few unreadable ones, removes duplicates (base.py).
        return self.convert_all(postings, self._to_job)

    def _fetch_page(self, offset: int) -> dict:
        body = {
            "appliedFacets": self._facets,
            "limit": self._page_size,
            "offset": offset,
            "searchText": "",
        }
        response = request_with_retry(
            self._client, "POST", self._api_url, json=body, sleep=self._sleep
        )
        try:
            data = response.json()
        except ValueError as error:
            raise FetchError(f"{self.company}: response is not JSON") from error

        # If Workday changes its API, fail loudly instead of returning nothing (FR-8).
        if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list):
            raise FetchError(f"{self.company}: unexpected response (no 'jobPostings' list)")
        return data

    def _to_job(self, posting: dict) -> JobPosting:
        """Convert one Workday posting into our shared JobPosting format."""
        # e.g. path = "/job/Israel-Haifa/Software-Student_JR0281401"
        title, path = required(posting, "title", "externalPath")

        # The job ID is in bulletFields; if missing, it's also the end of the path.
        bullets = posting.get("bulletFields")
        external_id = bullets[0] if bullets else path.rsplit("_", 1)[-1]

        return JobPosting(
            company=self.company,
            external_id=external_id,
            title=title,
            location=posting.get("locationsText", ""),
            url=self._job_base_url + path,
            posted_at=None,  # Workday only gives "Posted 2 Days Ago", not a real date
        )
