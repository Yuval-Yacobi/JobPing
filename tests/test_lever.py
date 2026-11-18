"""Lever fetcher tests (offline, with a fake site)."""

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from jobping.fetchers.base import FetchError
from jobping.fetchers.lever import LeverFetcher

FIXTURE = Path(__file__).parent / "fixtures" / "lever_postings.json"


def make_fetcher(handler, region: str = "eu") -> LeverFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LeverFetcher("mobileye", client, site="mobileye", region=region, sleep=lambda s: None)


def real_answer(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads(FIXTURE.read_text(encoding="utf-8")))


@pytest.mark.parametrize("region, host", [("eu", "api.eu.lever.co"), ("global", "api.lever.co")])
def test_calls_the_right_regional_api(region, host):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json=[])

    make_fetcher(handler, region=region).fetch()

    assert seen == [f"https://{host}/v0/postings/mobileye?mode=json"]


def test_unknown_region_is_rejected():
    with pytest.raises(ValueError, match="mars"):
        LeverFetcher("x", httpx.Client(), site="x", region="mars")


def test_converts_a_real_lever_posting():
    job = {j.external_id: j for j in make_fetcher(real_answer).fetch()}[
        "d85072cf-3d47-4c42-a760-2c691af6093b"
    ]

    assert job.title == "AI Algorithm Engineer - Vision Localization Group"
    assert job.location == "Jerusalem, Israel"
    assert job.url == "https://jobs.eu.lever.co/mobileye/d85072cf-3d47-4c42-a760-2c691af6093b"
    assert job.posted_at == datetime.fromtimestamp(1791279238.155, timezone.utc)   # ms → s


def test_keeps_israel_by_country_code_or_any_israeli_location():
    ids = sorted(j.external_id for j in make_fetcher(real_answer).fetch())

    # Jerusalem (country IL) ✓, Mumbai ✗, Munich + Petah Tikva (one location in Israel) ✓
    assert ids == ["0029e8b1-bdf1-4d0a-9895-7b5ee22c4837", "d85072cf-3d47-4c42-a760-2c691af6093b"]


def test_missing_date_gives_none():
    job = {j.external_id: j for j in make_fetcher(real_answer).fetch()}[
        "0029e8b1-bdf1-4d0a-9895-7b5ee22c4837"
    ]

    assert job.posted_at is None


def test_unknown_company_fails():
    # Lever answers 404 {"ok": false, "error": "Document not found"}
    fetcher = make_fetcher(lambda r: httpx.Response(404, json={"ok": False, "error": "Document not found"}))

    with pytest.raises(FetchError, match="404"):
        fetcher.fetch()


def test_changed_api_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"postings": []}))

    with pytest.raises(FetchError, match="not a list"):
        fetcher.fetch()


def test_posting_missing_title_fails_loudly():
    bad = {"id": "x", "hostedUrl": "https://x", "country": "IL"}
    fetcher = make_fetcher(lambda r: httpx.Response(200, json=[bad]))

    with pytest.raises(FetchError, match="text"):
        fetcher.fetch()
