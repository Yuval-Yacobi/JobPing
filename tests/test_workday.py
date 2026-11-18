"""Workday fetcher tests. They run offline: a fake 'site' answers instead of Workday."""

import json
from pathlib import Path

import httpx
import pytest

from jobping.fetchers.base import FetchError
from jobping.fetchers.registry import load_fetchers
from jobping.fetchers.workday import WorkdayFetcher

ROOT = Path(__file__).parent.parent
FIXTURE = Path(__file__).parent / "fixtures" / "workday_intel_page.json"


def no_sleep(seconds: float) -> None:
    """Used instead of time.sleep, so tests don't really wait."""


def make_fetcher(handler, page_size: int = 20) -> WorkdayFetcher:
    """A WorkdayFetcher whose HTTP requests go to `handler` instead of the internet."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return WorkdayFetcher(
        "intel",
        client,
        host="intel.wd1.myworkdayjobs.com",
        tenant="intel",
        site="External",
        facets={"locations": ["abc"]},
        page_size=page_size,
        sleep=no_sleep,
    )


def posting(job_id: str) -> dict:
    return {
        "title": f"Software Student {job_id}",
        "externalPath": f"/job/Israel-Haifa/Software-Student_{job_id}",
        "locationsText": "Israel, Haifa",
        "bulletFields": [job_id],
    }


# --- Converting the real response format -------------------------------------

def test_parses_real_workday_response():
    real_response = json.loads(FIXTURE.read_text(encoding="utf-8"))
    fetcher = make_fetcher(lambda request: httpx.Response(200, json=real_response))

    jobs = fetcher.fetch()

    assert len(jobs) == 2
    job = jobs[0]
    assert job.company == "intel"
    assert job.external_id == "JR0281401"
    assert job.title == "Practical Engineering Student -  Kiryat Gat"
    assert job.location == "Israel, Kiryat-Gat"
    assert job.url == (
        "https://intel.wd1.myworkdayjobs.com/External"
        "/job/Israel-Kiryat-Gat/Practical-Engineering-Student----Kiryat-Gat_JR0281401"
    )
    assert job.posted_at is None


def test_sends_the_configured_filters():
    seen_bodies = []

    def handler(request):
        seen_bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    make_fetcher(handler).fetch()

    assert seen_bodies[0]["appliedFacets"] == {"locations": ["abc"]}
    assert seen_bodies[0]["offset"] == 0


def test_job_id_falls_back_to_end_of_path():
    p = posting("JR123")
    del p["bulletFields"]
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"total": 1, "jobPostings": [p]}))

    assert fetcher.fetch()[0].external_id == "JR123"


# --- Paging ------------------------------------------------------------------

def test_reads_all_pages_even_though_total_is_only_on_page_one():
    all_postings = [posting(f"JR{i}") for i in range(5)]   # 5 jobs, 2 per page = 3 pages

    def handler(request):
        offset = json.loads(request.content)["offset"]
        return httpx.Response(200, json={
            "total": 5 if offset == 0 else 0,               # the real Workday quirk
            "jobPostings": all_postings[offset:offset + 2],
        })

    jobs = make_fetcher(handler, page_size=2).fetch()

    assert sorted(j.external_id for j in jobs) == [f"JR{i}" for i in range(5)]


def test_same_job_on_two_pages_is_kept_once():
    # If a new job is posted while we page, the list shifts and a job can repeat.
    pages = {0: [posting("JR1"), posting("JR2")], 2: [posting("JR2"), posting("JR3")]}

    def handler(request):
        offset = json.loads(request.content)["offset"]
        return httpx.Response(200, json={"total": 4, "jobPostings": pages.get(offset, [])})

    jobs = make_fetcher(handler, page_size=2).fetch()

    assert sorted(j.external_id for j in jobs) == ["JR1", "JR2", "JR3"]


# --- Errors and retries -------------------------------------------------------

def test_retries_after_429_then_succeeds():
    answers = iter([
        httpx.Response(429),
        httpx.Response(200, json={"total": 1, "jobPostings": [posting("JR1")]}),
    ])
    fetcher = make_fetcher(lambda request: next(answers))

    assert len(fetcher.fetch()) == 1


def test_gives_up_after_repeated_429():
    fetcher = make_fetcher(lambda request: httpx.Response(429))

    with pytest.raises(FetchError, match="429"):
        fetcher.fetch()


def recording_fetcher(handler, waits: list) -> WorkdayFetcher:
    """Like make_fetcher, but remembers every wait instead of skipping it."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return WorkdayFetcher("intel", client, host="h", tenant="t", site="s", facets={},
                          sleep=waits.append)


def test_429_waits_long_and_retries_only_once():
    calls, waits = [], []

    def handler(request):
        calls.append(1)
        return httpx.Response(429)

    with pytest.raises(FetchError, match="429"):
        recording_fetcher(handler, waits).fetch()

    assert len(calls) == 2                    # one retry only
    assert waits == [2.5, 30]                 # polite pause, then a long rate-limit wait


def test_server_error_retries_quickly_with_backoff():
    calls, waits = [], []

    def handler(request):
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(FetchError, match="503"):
        recording_fetcher(handler, waits).fetch()

    assert len(calls) == 3
    assert waits == [2.5, 2.0, 4.0]           # polite pause, then 2s, 4s


def test_honors_retry_after_header():
    answers = iter([httpx.Response(429, headers={"Retry-After": "7"}),
                    httpx.Response(200, json={"total": 0, "jobPostings": []})])
    waits = []

    recording_fetcher(lambda r: next(answers), waits).fetch()

    assert waits == [2.5, 7.0]


def test_pauses_before_every_page():
    pages = {0: [posting(f"A{i}") for i in range(20)], 20: [posting("B")]}
    waits = []

    def handler(request):
        offset = json.loads(request.content)["offset"]
        return httpx.Response(200, json={"total": 21, "jobPostings": pages[offset]})

    recording_fetcher(handler, waits).fetch()

    assert waits == [2.5, 2.5]                # one pause before each of the 2 pages


def test_client_error_is_not_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(FetchError, match="404"):
        make_fetcher(handler).fetch()
    assert len(calls) == 1   # 404 means "wrong address": retrying won't help


def test_changed_api_fails_loudly():
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"something": "else"}))

    with pytest.raises(FetchError, match="jobPostings"):
        fetcher.fetch()


def test_one_unreadable_posting_is_skipped_not_fatal():
    # Real case (2026-11-18): NVIDIA sent ONE posting with only an ID, which used
    # to make all 389 NVIDIA jobs fail.
    half_empty = {"bulletFields": ["JR2028826"]}
    page = [posting("JR1"), half_empty, posting("JR2"), posting("JR3")]
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"total": 4, "jobPostings": page}))

    assert sorted(j.external_id for j in fetcher.fetch()) == ["JR1", "JR2", "JR3"]


def test_mostly_unreadable_postings_fail_loudly():
    # If most postings can't be read, the site's format probably changed (FR-8).
    page = [{"bulletFields": ["A"]}, {"bulletFields": ["B"]}, posting("JR1")]
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"total": 3, "jobPostings": page}))

    with pytest.raises(FetchError, match="2 of 3 postings unreadable"):
        fetcher.fetch()


def test_posting_missing_title_fails_loudly():
    bad = posting("JR1")
    del bad["title"]
    fetcher = make_fetcher(lambda r: httpx.Response(200, json={"total": 1, "jobPostings": [bad]}))

    with pytest.raises(FetchError, match="title"):
        fetcher.fetch()


# --- Config -------------------------------------------------------------------

def test_real_company_config_loads():
    fetchers = load_fetchers(ROOT / "config" / "companies.yaml", httpx.Client())
    keys = [f.company for f in fetchers]

    assert {"intel", "nvidia"} <= set(keys)
    assert len(keys) == len(set(keys)), "company keys must be unique (they're stored in the database)"


def test_bad_config_entries_fail_only_their_own_company(tmp_path):
    # Found on 2026-11-18: one unknown platform crashed the run for ALL companies.
    config = tmp_path / "companies.yaml"
    config.write_text(
        "companies:\n"
        "  - {key: typo, platform: workdy}\n"                              # unknown platform
        "  - {key: missing, platform: workday, tenant: t, site: s}\n"      # no host
        "  - {key: good, platform: greenhouse, board: good}\n"
    )

    fetchers = {f.company: f for f in load_fetchers(config, httpx.Client())}

    assert set(fetchers) == {"typo", "missing", "good"}        # nothing stops loading
    with pytest.raises(FetchError, match="unknown platform 'workdy'"):
        fetchers["typo"].fetch()
    with pytest.raises(FetchError, match="host"):
        fetchers["missing"].fetch()
