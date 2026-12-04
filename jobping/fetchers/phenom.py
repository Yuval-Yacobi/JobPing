"""Adapter for careers sites built on Phenom (Cisco).

Phenom sites have no public API, but the search page EMBEDS its results as JSON:
    <script> ... phApp.ddo = {"eagerLoadRefineSearch": {"totalHits": 49,
                               "data": {"jobs": [...]}}, ...}; phApp.experimentData = ...
We read that data page by page (10 jobs per page, &from=0, 10, 20, ...).
Like Apple, this is NOT an official API: a redesign fails loudly (FetchError) and
JobPing emails a PROBLEM. Research: docs/research/companies-phase2.md, pass 9.
"""

import json
import re
import time
from collections.abc import Callable

import httpx

from jobping.fetchers.base import Fetcher, FetchError, parse_iso_time, required
from jobping.fetchers.client import request_with_retry
from jobping.locations import is_in_israel
from jobping.models import JobPosting

# The embedded data: a JavaScript object (= JSON) assigned to phApp.ddo, followed by
# the next "phApp." statement. Decoded ONCE (unlike Apple, it isn't inside a string).
EMBEDDED_DATA = re.compile(r"phApp\.ddo\s*=\s*(\{.*?\});\s*phApp\.", re.S)
MAX_PAGES = 100      # safety stop (1,000 jobs)
PAGE_DELAY = 2.0     # seconds before every request, to be polite (NFR-2)


class PhenomFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        host: str,                      # e.g. "careers.cisco.com"
        site_path: str = "global/en",   # the site's language section
        country: str = "Israel",
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        self._client = client
        self._base = f"https://{host}/{site_path.strip('/')}"
        self._country = country
        self._sleep = sleep

    def fetch(self) -> list[JobPosting]:
        postings: list = []
        total = None
        for _ in range(MAX_PAGES):
            self._sleep(PAGE_DELAY)
            search = self._fetch_page(start=len(postings))
            jobs = search["data"]["jobs"]
            if total is None:
                total = search.get("totalHits") or 0
            postings.extend(jobs)
            if not jobs or len(postings) >= total:
                break
        else:   # the loop ran out of pages without reaching the total
            raise FetchError(f"{self.company}: more than {MAX_PAGES} pages, stopping")

        israeli = [p for p in postings if self._in_country(p)]   # double-check the site's filter
        return self.convert_all(israeli, self._to_job)

    def _fetch_page(self, start: int) -> dict:
        # Note: adding "&s=1" (as the site's own "next" link does) DROPS the country
        # filter, so we send only qcountry + from.
        params = {"qcountry": self._country, "from": start}
        response = request_with_retry(
            self._client, "GET", f"{self._base}/search-results", params=params, sleep=self._sleep,
        )
        match = EMBEDDED_DATA.search(response.text)
        if not match:
            raise FetchError(f"{self.company}: page no longer contains job data (site changed?)")
        try:
            search = json.loads(match.group(1))["eagerLoadRefineSearch"]
            jobs = search["data"]["jobs"]
        except (ValueError, KeyError, TypeError) as error:
            raise FetchError(f"{self.company}: embedded job data has a new format") from error
        if not isinstance(jobs, list):
            raise FetchError(f"{self.company}: unexpected job data (no 'jobs' list)")
        return search

    def _in_country(self, posting) -> bool:
        """The main country, or ANY of a multi-location job's places, is Israel."""
        if not isinstance(posting, dict):
            return False
        if posting.get("country") == self._country:
            return True
        return any(is_in_israel(place) for place in posting.get("multi_location") or [])

    def _to_job(self, posting: dict) -> JobPosting:
        """Convert one Phenom job into our shared JobPosting format."""
        job_id, title = required(posting, "jobId", "title")
        # A multi-location job may list e.g. Zurich first: show its Israeli places.
        places = [p for p in posting.get("multi_location") or [] if is_in_israel(p)]
        return JobPosting(
            company=self.company,
            external_id=str(job_id),       # e.g. "2027015"
            title=title.strip(),
            location="; ".join(places) or posting.get("location") or "",
            url=f"{self._base}/job/{job_id}",
            posted_at=parse_iso_time(posting.get("postedDate")),
        )
