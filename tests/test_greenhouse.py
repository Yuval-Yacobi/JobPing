"""Greenhouse fetcher + Israel location tests (offline, with a fake site)."""

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from jobping.fetchers.base import FetchError
from jobping.fetchers.greenhouse import GreenhouseFetcher
from jobping.locations import is_in_israel

FIXTURE = Path(__file__).parent / "fixtures" / "greenhouse_page.json"


def make_fetcher(handler) -> GreenhouseFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GreenhouseFetcher("wiz", client, board="wizinc", sleep=lambda s: None)


def real_answer(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads(FIXTURE.read_text(encoding="utf-8")))


# --- Israel locations ---------------------------------------------------------

@pytest.mark.parametrize("location", [
    "Tel Aviv", "tel aviv", "Herzliya", "Israel - Raanana", "Tel Aviv/ Netanya, Israel",
    "Herzliya, Tel Aviv District, Israel", "Rehovot,ISR", "PETAH TIKVA", "Yokneam",
])
def test_israeli_locations(location):
    assert is_in_israel(location)


@pytest.mark.parametrize("location", [
    "New York City", "Chicago, IL", "Remote", "London, UK", "Lodi, CA", "", "Bangalore, India",
])
def test_non_israeli_locations(location):
    assert not is_in_israel(location)


# --- Fetcher ------------------------------------------------------------------

def test_calls_the_official_api_for_the_board():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"jobs": [], "meta": {"total": 0}})

    make_fetcher(handler).fetch()

    assert seen == ["https://boards-api.greenhouse.io/v1/boards/wizinc/jobs"]


def test_keeps_only_israeli_jobs():
    jobs = make_fetcher(real_answer).fetch()

    assert sorted(j.external_id for j in jobs) == ["4700000001", "4700000002"]   # not New York


def test_converts_a_real_greenhouse_job():
    job = {j.external_id: j for j in make_fetcher(real_answer).fetch()}["4700000001"]

    assert job.company == "wiz"
    assert job.title == "Software Engineering Student"
    assert job.location == "Tel Aviv, Israel"
    assert job.url == "https://www.wiz.io/careers/job/4700000001/:title?gh_jid=4700000001"
    # 09:00 Israel time (+02:00) = 07:00 UTC
    assert job.posted_at == datetime(2026, 11, 10, 7, 0, tzinfo=timezone.utc)


def test_missing_first_published_gives_no_date():
    job = {j.external_id: j for j in make_fetcher(real_answer).fetch()}["4700000002"]

    assert job.posted_at is None


def test_changed_api_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"positions": []}))

    with pytest.raises(FetchError, match="jobs"):
        fetcher.fetch()


def test_job_missing_title_fails_loudly():
    bad = {"id": 1, "absolute_url": "https://x", "location": {"name": "Tel Aviv"}}
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"jobs": [bad]}))

    with pytest.raises(FetchError, match="title"):
        fetcher.fetch()


def test_unknown_board_fails():
    fetcher = make_fetcher(lambda r: httpx.Response(404))

    with pytest.raises(FetchError, match="404"):
        fetcher.fetch()
