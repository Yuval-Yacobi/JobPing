"""Ashby fetcher tests (offline, with a fake site)."""

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from jobping.fetchers.ashby import AshbyFetcher
from jobping.fetchers.base import FetchError

FIXTURE = Path(__file__).parent / "fixtures" / "ashby_board.json"


def make_fetcher(handler) -> AshbyFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return AshbyFetcher("monday", client, board="monday.com", sleep=lambda s: None)


def real_answer(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_calls_the_official_api_for_the_board():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"jobs": []})

    make_fetcher(handler).fetch()

    assert seen == ["https://api.ashbyhq.com/posting-api/job-board/monday.com"]


def test_keeps_listed_israeli_jobs_only():
    ids = sorted(j.external_id for j in make_fetcher(real_answer).fetch())

    # Tel Aviv (country Israel) ✓, New York ✗, London + secondary Tel Aviv ✓, hidden ✗
    assert ids == ["11111111-0000-0000-0000-000000000002", "7dfc9f36-1eab-42aa-b9c8-56e1d7b7bbb6"]


def test_converts_a_real_ashby_job():
    job = {j.external_id: j for j in make_fetcher(real_answer).fetch()}[
        "7dfc9f36-1eab-42aa-b9c8-56e1d7b7bbb6"
    ]

    assert job.title == "Equity manager"
    assert job.location == "Tel Aviv"
    assert job.url == "https://jobs.ashbyhq.com/monday.com/7dfc9f36-1eab-42aa-b9c8-56e1d7b7bbb6"
    assert job.posted_at == datetime(2026, 10, 28, 13, 49, 32, 512000, tzinfo=timezone.utc)


def test_changed_api_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"postings": []}))

    with pytest.raises(FetchError, match="jobs"):
        fetcher.fetch()


def test_job_missing_title_fails_loudly():
    bad = {"id": "x", "jobUrl": "https://x", "location": "Tel Aviv"}
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"jobs": [bad]}))

    with pytest.raises(FetchError, match="title"):
        fetcher.fetch()
