"""Comeet fetcher tests (offline, with a fake site)."""

import json
from pathlib import Path

import httpx
import pytest

from jobping.fetchers.base import FetchError
from jobping.fetchers.comeet import ComeetFetcher
from jobping.fetchers.registry import MisconfiguredFetcher, load_fetchers

FIXTURE = Path(__file__).parent / "fixtures" / "comeet_positions.json"


def make_fetcher(handler) -> ComeetFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ComeetFetcher("fiverr", client, company_uid="60.002", token="ABC123", sleep=lambda s: None)


def real_answer(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_calls_the_careers_api_with_company_id_and_token():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json=[])

    make_fetcher(handler).fetch()

    assert seen == ["https://www.comeet.co/careers-api/2.0/company/60.002/positions?token=ABC123"]


def test_keeps_public_israeli_positions_only():
    ids = sorted(j.external_id for j in make_fetcher(real_answer).fetch())

    # Herzliya (IL) ✓, Kyiv ✗, Tel Aviv by city name ✓, internal-only ✗
    assert ids == ["37.47B", "54.D6F"]


def test_converts_a_real_comeet_position():
    jobs = {j.external_id: j for j in make_fetcher(real_answer).fetch()}

    assert jobs["37.47B"].title == "AI Engineer"
    assert jobs["37.47B"].location == "Herzliya"
    assert jobs["37.47B"].posted_at is None            # Comeet has no real posting date
    # The company's own job page is preferred over Comeet's hosted page.
    assert jobs["54.D6F"].url == "https://www.fiverr.com/jobs/NTQuRDZG"


def test_wrong_token_fails_clearly():
    error = {"status": 400, "message": "Account uid or token are not valid"}
    fetcher = make_fetcher(lambda r: httpx.Response(400, json=error))

    with pytest.raises(FetchError, match="400"):
        fetcher.fetch()


def test_changed_api_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"positions": []}))

    with pytest.raises(FetchError, match="not a list"):
        fetcher.fetch()


def test_unquoted_company_id_in_yaml_is_caught(tmp_path):
    # Unquoted, YAML reads 19.000 as the number 19.0: a silently WRONG company ID.
    config = tmp_path / "companies.yaml"
    config.write_text(
        "companies:\n"
        "  - {key: bad, platform: comeet, company_uid: 19.000, token: 'T'}\n"
        "  - {key: good, platform: comeet, company_uid: '19.000', token: 'T'}\n"
    )

    fetchers = {f.company: f for f in load_fetchers(config, httpx.Client())}

    assert isinstance(fetchers["bad"], MisconfiguredFetcher)
    assert "quoted" in fetchers["bad"].problem
    assert isinstance(fetchers["good"], ComeetFetcher)
