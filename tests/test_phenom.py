"""Phenom (Cisco) fetcher tests (offline). The fake site returns HTML pages with the
job data embedded the way Cisco's real page does it: phApp.ddo = {...}; phApp.xxx = ..."""

import json
from datetime import datetime, timezone

import httpx
import pytest

from jobping.fetchers.base import FetchError
from jobping.fetchers.phenom import PhenomFetcher


def phenom_page(jobs: list[dict], total: int) -> httpx.Response:
    ddo = {"siteConfig": {}, "eagerLoadRefineSearch": {"status": 200, "hits": len(jobs),
                                                       "totalHits": total, "data": {"jobs": jobs}}}
    html = (f'<html><script>phApp.ddo = {json.dumps(ddo)}; phApp.experimentData = {{}}; '
            f'phApp.inlinePreview = false;</script></html>')
    return httpx.Response(200, text=html)


def job(job_id: str, country: str = "Israel", places: list[str] | None = None,
        title: str = "Hardware Engineering Student") -> dict:
    location = places[0] if places else f"Caesarea, {country}"
    return {
        "jobId": job_id,
        "title": title,
        "location": location,
        "country": country,
        "multi_location": places or [location],
        "postedDate": "2026-10-06T00:00:00.000+0000",
    }


def make_fetcher(handler) -> PhenomFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return PhenomFetcher("cisco", client, host="careers.cisco.com", sleep=lambda s: None)


def test_asks_for_israel_page_by_page_without_the_s_parameter():
    seen = []

    def handler(request):
        seen.append(request.url)
        return phenom_page([], 0)

    make_fetcher(handler).fetch()

    assert seen[0].path == "/global/en/search-results"
    assert dict(seen[0].params) == {"qcountry": "Israel", "from": "0"}   # "s=1" drops the filter


def test_reads_all_pages_until_the_total():
    pages = {0: [job(str(i)) for i in range(10)], 10: [job("10"), job("11")]}

    def handler(request):
        return phenom_page(pages.get(int(request.url.params["from"]), []), total=12)

    assert len(make_fetcher(handler).fetch()) == 12


def test_converts_a_real_format_cisco_job():
    jobs = make_fetcher(lambda r: phenom_page([job("2027418")], 1)).fetch()

    assert jobs[0].external_id == "2027418"
    assert jobs[0].location == "Caesarea, Israel"
    assert jobs[0].url == "https://careers.cisco.com/global/en/job/2027418"
    assert jobs[0].posted_at == datetime(2026, 10, 6, tzinfo=timezone.utc)


def test_multi_location_job_keeps_and_shows_its_israeli_place():
    # Real case: listed under Zurich, but also open in Tel Aviv.
    multi = job("2029612", country="Switzerland",
                places=["Zurich, Switzerland", "Tel Aviv-Yafo, Israel", "Athens, Greece"])
    jobs = make_fetcher(lambda r: phenom_page([multi], 1)).fetch()

    assert jobs[0].location == "Tel Aviv-Yafo, Israel"


def test_drops_jobs_outside_israel():
    egypt = job("2", country="Egypt", places=["Cairo, Egypt"])
    jobs = make_fetcher(lambda r: phenom_page([job("1"), egypt], 2)).fetch()

    assert [j.external_id for j in jobs] == ["1"]


def test_page_without_embedded_data_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, text="<html>new design</html>"))

    with pytest.raises(FetchError, match="no longer contains job data"):
        fetcher.fetch()


def test_changed_data_format_fails_loudly():
    html = '<script>phApp.ddo = {"somethingElse": {}}; phApp.x = 1;</script>'
    fetcher = make_fetcher(lambda r: httpx.Response(200, text=html))

    with pytest.raises(FetchError, match="new format"):
        fetcher.fetch()
