"""Adapter for Apple, which runs its own careers site (jobs.apple.com).

Apple has no public jobs API, but its search page EMBEDS the results as JSON:
    <script>window.__staticRouterHydrationData = JSON.parse("...");</script>
    → loaderData.search.searchResults (20 per page) + totalRecords
We read that data, page by page (&page=1, 2, ...).
This is NOT an official API: if Apple redesigns the page, this adapter fails loudly
(FetchError) and JobPing emails a PROBLEM. Research: docs/research/companies-phase2.md.
"""

import json
import re
import time
from collections.abc import Callable

import httpx

from jobping.fetchers.base import Fetcher, FetchError, parse_iso_time, required
from jobping.fetchers.client import request_with_retry
from jobping.models import JobPosting

SEARCH_URL = "https://jobs.apple.com/{locale}/search"
JOB_URL = "https://jobs.apple.com/{locale}/details/{job_id}/{slug}"
# The embedded data: a JSON string inside JSON.parse("..."), so it's decoded TWICE.
EMBEDDED_DATA = re.compile(r'window\.__staticRouterHydrationData\s*=\s*JSON\.parse\((".*?")\);', re.S)
MAX_PAGES = 100      # safety stop (2,000 jobs)
PAGE_DELAY = 2.0     # seconds before every request, to be polite (NFR-2)


class AppleFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        locale: str = "en-il",                # the Israeli version of the site
        location: str = "israel-ISR",         # Apple's own location filter for Israel
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        self._client = client
        self._locale = locale
        self._location = location
        self._sleep = sleep

    def fetch(self) -> list[JobPosting]:
        postings: list = []
        total = None
        for page in range(1, MAX_PAGES + 1):
            self._sleep(PAGE_DELAY)
            search = self._fetch_page(page)
            results = search["searchResults"]
            if total is None:
                total = search.get("totalRecords") or 0
            postings.extend(results)
            if not results or len(postings) >= total:
                break
        else:   # the loop ran out of pages without reaching the total
            raise FetchError(f"{self.company}: more than {MAX_PAGES} pages, stopping")

        israeli = [p for p in postings if _in_israel(p)]   # double-check the site's filter
        return self.convert_all(israeli, self._to_job)

    def _fetch_page(self, page: int) -> dict:
        url = SEARCH_URL.format(locale=self._locale)
        params = {"location": self._location, "page": page}
        response = request_with_retry(self._client, "GET", url, params=params, sleep=self._sleep)

        match = EMBEDDED_DATA.search(response.text)
        if not match:
            raise FetchError(f"{self.company}: page no longer contains job data (site changed?)")
        try:
            data = json.loads(json.loads(match.group(1)))   # decode the string, then the JSON
            search = data["loaderData"]["search"]
        except (ValueError, KeyError, TypeError) as error:
            raise FetchError(f"{self.company}: embedded job data has a new format") from error
        if not isinstance(search, dict) or not isinstance(search.get("searchResults"), list):
            raise FetchError(f"{self.company}: unexpected job data (no 'searchResults' list)")
        return search

    def _to_job(self, posting: dict) -> JobPosting:
        """Convert one Apple job into our shared JobPosting format."""
        position_id, title, slug = required(posting, "positionId", "postingTitle", "transformedPostingTitle")
        locations = posting.get("locations") or [{}]
        return JobPosting(
            company=self.company,
            external_id=str(position_id),       # Apple's requisition number, e.g. "200695651"
            title=title,
            location=(locations[0] or {}).get("name") or "",
            # The site's own link format uses the full id, e.g. "200695651-0865".
            url=JOB_URL.format(locale=self._locale, job_id=posting.get("id") or position_id, slug=slug),
            posted_at=parse_iso_time(posting.get("postDateInGMT")),
        )


def _in_israel(posting) -> bool:
    """Apple gives a country per location: "iso-country-ISR" / "Israel"."""
    if not isinstance(posting, dict):
        return False
    return any(
        (loc or {}).get("countryID") == "iso-country-ISR" or (loc or {}).get("countryName") == "Israel"
        for loc in posting.get("locations") or []
    )
