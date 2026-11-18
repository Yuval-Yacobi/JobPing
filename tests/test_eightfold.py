"""Eightfold fetcher tests (offline, with a fake site)."""

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from jobping.fetchers.base import FetchError
from jobping.fetchers.eightfold import EightfoldFetcher
from jobping.fetchers.registry import load_fetchers

FIXTURE = Path(__file__).parent / "fixtures" / "eightfold_page.json"


def make_fetcher(handler) -> EightfoldFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return EightfoldFetcher("amdocs", client, host="jobs.amdocs.com", domain="amdocs.com",
                            sleep=lambda s: None)


def real_answer(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads(FIXTURE.read_text(encoding="utf-8")))


def position(job_id: str) -> dict:
    return {"id": int(job_id), "atsJobId": job_id, "name": f"Software Student {job_id}",
            "locations": ["Israel- RAANANA"], "standardizedLocations": ["IL"],
            "postedTs": 1794393754, "positionUrl": f"/careers/job/{job_id}"}


def page(positions: list[dict], count: int) -> httpx.Response:
    return httpx.Response(200, json={"status": 200, "error": {"message": ""},
                                     "data": {"positions": positions, "count": count}})


def test_sends_company_domain_and_israel_location():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return page([], 0)

    make_fetcher(handler).fetch()

    assert seen[0] == {"domain": "amdocs.com", "query": "", "location": "Israel", "start": "0"}


def test_converts_a_real_eightfold_position():
    jobs = {j.external_id: j for j in make_fetcher(real_answer).fetch()}
    job = jobs["214339"]

    assert job.title == "Commercial Legal Counsel"
    assert job.location == "Israel- RAANANA (Amdocs Site)"
    assert job.url == "https://jobs.amdocs.com/careers/job/563431015237409"
    assert job.posted_at == datetime.fromtimestamp(1794393754, timezone.utc)


def test_keeps_only_israel_even_if_the_site_filter_slips():
    ids = sorted(j.external_id for j in make_fetcher(real_answer).fetch())

    assert ids == ["200062916", "214339"]    # the Pune (India) job is dropped


def test_reads_all_pages():
    pages = {0: [position(str(i)) for i in range(10)], 10: [position("10"), position("11")]}

    def handler(request):
        start = int(request.url.params["start"])
        return page(pages.get(start, []), count=12)

    assert len(make_fetcher(handler).fetch()) == 12


def test_error_inside_the_body_fails_loudly():
    error = {"status": 403, "error": {"message": "Not authorized for PCSX"}, "data": {}}
    fetcher = make_fetcher(lambda r: httpx.Response(200, json=error))

    with pytest.raises(FetchError, match="Not authorized"):
        fetcher.fetch()


def test_changed_api_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"status": 200, "data": {"jobs": []}}))

    with pytest.raises(FetchError, match="positions"):
        fetcher.fetch()


def test_position_missing_name_fails_loudly():
    bad = position("1")
    del bad["name"]
    fetcher = make_fetcher(lambda r: page([bad], 1))

    with pytest.raises(FetchError, match="name"):
        fetcher.fetch()


def test_disabled_companies_are_skipped(tmp_path):
    config = tmp_path / "companies.yaml"
    config.write_text(
        "companies:\n"
        "  - {key: a, platform: eightfold, host: h, domain: d}\n"
        "  - {key: b, platform: eightfold, host: h, domain: d, enabled: false}\n"
    )

    assert [f.company for f in load_fetchers(config, httpx.Client())] == ["a"]
