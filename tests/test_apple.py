"""Apple fetcher tests (offline). The fake site returns HTML pages with embedded JSON,
built the same way Apple's real page does it: JSON.parse("<JSON as a string>")."""

import json
from datetime import datetime, timezone

import httpx
import pytest

from jobping.fetchers.apple import AppleFetcher
from jobping.fetchers.base import FetchError


def apple_page(results: list[dict], total: int) -> httpx.Response:
    data = {"loaderData": {"search": {"searchResults": results, "totalRecords": total}}}
    embedded = json.dumps(json.dumps(data))      # JSON → string → a JavaScript string literal
    html = f"<html><script>window.__staticRouterHydrationData = JSON.parse({embedded});</script></html>"
    return httpx.Response(200, text=html)


def job(position_id: str, country: str = "Israel", title: str = "SW Engineering Student") -> dict:
    return {
        "id": f"{position_id}-0865",
        "positionId": position_id,
        "postingTitle": title,
        "transformedPostingTitle": "sw-engineering-student",
        "postDateInGMT": "2026-11-18T11:18:59.543Z",
        "locations": [{"name": "Herzliya", "countryName": country,
                       "countryID": "iso-country-ISR" if country == "Israel" else "iso-country-USA"}],
    }


def make_fetcher(handler) -> AppleFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return AppleFetcher("apple", client, sleep=lambda s: None)


def test_asks_for_israel_page_by_page():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return apple_page([], 0)

    make_fetcher(handler).fetch()

    assert str(seen[0]) == str({"location": "israel-ISR", "page": "1"})


def test_reads_all_pages_until_the_total():
    pages = {1: [job(str(i)) for i in range(20)], 2: [job("20"), job("21")]}

    def handler(request):
        return apple_page(pages.get(int(request.url.params["page"]), []), total=22)

    assert len(make_fetcher(handler).fetch()) == 22


def test_converts_a_real_format_apple_job():
    jobs = make_fetcher(lambda r: apple_page([job("200695651")], 1)).fetch()

    assert jobs[0].external_id == "200695651"
    assert jobs[0].location == "Herzliya"
    assert jobs[0].url == "https://jobs.apple.com/en-il/details/200695651-0865/sw-engineering-student"
    assert jobs[0].posted_at == datetime(2026, 11, 18, 11, 18, 59, 543000, tzinfo=timezone.utc)


def test_drops_jobs_outside_israel():
    jobs = make_fetcher(lambda r: apple_page([job("1"), job("2", country="United States")], 2)).fetch()

    assert [j.external_id for j in jobs] == ["1"]


def test_page_without_embedded_data_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, text="<html>new design</html>"))

    with pytest.raises(FetchError, match="no longer contains job data"):
        fetcher.fetch()


def test_changed_data_format_fails_loudly():
    data = json.dumps(json.dumps({"loaderData": {"jobs": []}}))
    html = f"<script>window.__staticRouterHydrationData = JSON.parse({data});</script>"
    fetcher = make_fetcher(lambda r: httpx.Response(200, text=html))

    with pytest.raises(FetchError, match="new format"):
        fetcher.fetch()


def test_job_missing_title_fails_loudly():
    bad = job("1")
    del bad["postingTitle"]

    with pytest.raises(FetchError, match="postingTitle"):
        make_fetcher(lambda r: apple_page([bad], 1)).fetch()
