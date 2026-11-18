"""Adapter for companies whose jobs are on Lever (Mobileye, ...).

Uses Lever's OFFICIAL public postings API:
    GET https://api.lever.co/v0/postings/{site}?mode=json       (global)
    GET https://api.eu.lever.co/v0/postings/{site}?mode=json    (EU accounts)
One request returns ALL of a company's jobs, as a JSON list. Each job has a
"country" code, so filtering to Israel is exact ("IL").
"""

import time
from collections.abc import Callable
from datetime import datetime, timezone

import httpx

from jobping.fetchers.base import Fetcher, FetchError
from jobping.fetchers.client import request_with_retry
from jobping.locations import is_in_israel
from jobping.models import JobPosting

API_HOSTS = {
    "global": "api.lever.co",
    "eu": "api.eu.lever.co",     # companies with EU data residency (e.g. Mobileye)
}


class LeverFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        site: str,                     # the company's Lever name, e.g. "mobileye"
        region: str = "global",        # "global" or "eu"
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        if region not in API_HOSTS:
            raise ValueError(f"company '{company}': unknown Lever region '{region}'")
        self._client = client
        self._url = f"https://{API_HOSTS[region]}/v0/postings/{site}"
        self._sleep = sleep

    def fetch(self) -> list[JobPosting]:
        response = request_with_retry(
            self._client, "GET", self._url, params={"mode": "json"}, sleep=self._sleep
        )
        try:
            postings = response.json()
        except ValueError as error:
            raise FetchError(f"{self.company}: response is not JSON") from error

        # Success = a JSON list. Anything else means the API changed (FR-8).
        if not isinstance(postings, list):
            raise FetchError(f"{self.company}: unexpected response (not a list of postings)")

        jobs: dict[str, JobPosting] = {}
        for posting in postings:
            if _in_israel(posting):
                job = self._to_job(posting)
                jobs[job.external_id] = job
        return list(jobs.values())

    def _to_job(self, posting: dict) -> JobPosting:
        """Convert one Lever posting into our shared JobPosting format."""
        try:
            external_id = posting["id"]          # a UUID, e.g. "d85072cf-3d47-..."
            title = posting["text"]
            url = posting["hostedUrl"]
        except KeyError as error:
            raise FetchError(f"{self.company}: posting is missing field {error}") from error

        created_ms = posting.get("createdAt")    # milliseconds since 1970
        return JobPosting(
            company=self.company,
            external_id=external_id,
            title=title,
            location=(posting.get("categories") or {}).get("location") or "",
            url=url,
            posted_at=datetime.fromtimestamp(created_ms / 1000, timezone.utc) if created_ms else None,
        )


def _in_israel(posting: dict) -> bool:
    """Lever gives a country code ("IL"); fall back to the location names."""
    if posting.get("country") == "IL":
        return True
    categories = posting.get("categories") or {}
    places = [categories.get("location") or ""] + list(categories.get("allLocations") or [])
    return any(is_in_israel(place) for place in places)
