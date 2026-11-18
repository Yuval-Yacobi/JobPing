"""Adapter for companies whose jobs are on Comeet (Fiverr, SolarEdge, VAST Data, ...).

Comeet is an Israeli hiring platform, popular with Israeli startups. Uses Comeet's
documented Careers API (built for companies' own career sites):
    GET https://www.comeet.co/careers-api/2.0/company/{company_uid}/positions?token={token}
Each company needs its Comeet company ID ("60.002") and its PUBLIC token, both
visible on its public page comeet.com/jobs/<name>/<company ID>.
Research: docs/research/companies-phase2.md (pass 6).
"""

import time
from collections.abc import Callable

import httpx

from jobping.fetchers.base import Fetcher, FetchError, required
from jobping.fetchers.client import request_with_retry
from jobping.locations import is_in_israel
from jobping.models import JobPosting

API_URL = "https://www.comeet.co/careers-api/2.0/company/{company_uid}/positions"


class ComeetFetcher(Fetcher):
    def __init__(
        self,
        company: str,
        client: httpx.Client,
        *,
        company_uid: str,              # e.g. "60.002"  (must be quoted in YAML!)
        token: str,                    # the company's public careers-API token
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(company)
        # YAML reads an unquoted 19.000 as the NUMBER 19.0, which is a different ID.
        if not isinstance(company_uid, str) or not isinstance(token, str):
            raise ValueError(f"company '{company}': company_uid and token must be quoted text")
        self._client = client
        self._url = API_URL.format(company_uid=company_uid)
        self._token = token
        self._sleep = sleep

    def fetch(self) -> list[JobPosting]:
        response = request_with_retry(
            self._client, "GET", self._url, params={"token": self._token}, sleep=self._sleep
        )
        try:
            positions = response.json()
        except ValueError as error:
            raise FetchError(f"{self.company}: response is not JSON") from error

        # Success = a JSON list of positions. Anything else means the API changed (FR-8).
        if not isinstance(positions, list):
            raise FetchError(f"{self.company}: unexpected response (not a list of positions)")

        # "is_internal" positions are for current employees only.
        israeli = [p for p in positions if _in_israel(p) and not p.get("is_internal")]
        return self.convert_all(israeli, self._to_job)

    def _to_job(self, position: dict) -> JobPosting:
        """Convert one Comeet position into our shared JobPosting format."""
        uid, title = required(position, "uid", "name")        # uid e.g. "37.47B"
        # The company's own job page if it has one, else Comeet's hosted page.
        url = (position.get("url_active_page") or position.get("url_comeet_hosted_page")
               or position.get("position_url"))
        if not url:
            raise FetchError(f"position {uid} has no link")
        return JobPosting(
            company=self.company,
            external_id=uid,
            title=title,
            location=(position.get("location") or {}).get("name") or "",
            url=url,
            # Comeet only gives "time_updated", which is NOT the posting date: better none.
            posted_at=None,
        )


def _in_israel(position) -> bool:
    """Comeet gives a country code ("IL"); fall back to the location's name and city."""
    if not isinstance(position, dict):
        return False
    location = position.get("location") or {}
    if location.get("country") == "IL":
        return True
    return is_in_israel(location.get("name") or "") or is_in_israel(location.get("city") or "")
