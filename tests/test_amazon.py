"""Amazon fetcher tests (offline). The fake site answers in the real search.json format."""

from datetime import datetime, timezone

import httpx
import pytest

from jobping.fetchers.amazon import AmazonFetcher, _parse_date
from jobping.fetchers.base import FetchError


def answer(jobs: list[dict], hits: int, error=None) -> httpx.Response:
    return httpx.Response(200, json={"error": error, "hits": hits, "facets": {}, "jobs": jobs})


def job(job_id: str, country: str = "ISR", title: str = "Verification student") -> dict:
    return {
        "id": f"uuid-{job_id}",
        "id_icims": job_id,
        "title": title,
        "city": "Haifa",
        "location": "IL, Haifa",
        "country_code": country,
        "job_path": f"/en/jobs/{job_id}/verification-student",
        "posted_date": "November 26, 2026",
    }


def make_fetcher(handler) -> AmazonFetcher:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return AmazonFetcher("amazon", client, sleep=lambda s: None)


def test_asks_for_israel_newest_first():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return answer([], 0)

    make_fetcher(handler).fetch()

    assert seen[0]["normalized_country_code[]"] == "ISR"
    assert seen[0]["offset"] == "0"
    assert seen[0]["sort"] == "recent"


def test_reads_all_pages_until_the_total():
    pages = {0: [job(str(i)) for i in range(100)], 100: [job("100"), job("101")]}

    def handler(request):
        return answer(pages.get(int(request.url.params["offset"]), []), hits=102)

    assert len(make_fetcher(handler).fetch()) == 102


def test_converts_a_real_format_amazon_job():
    jobs = make_fetcher(lambda r: answer([job("10612746")], 1)).fetch()

    assert jobs[0].external_id == "10612746"
    assert jobs[0].title == "Verification student"
    assert jobs[0].location == "Haifa"
    assert jobs[0].url == "https://www.amazon.jobs/en/jobs/10612746/verification-student"
    assert jobs[0].posted_at == datetime(2026, 11, 26, tzinfo=timezone.utc)


def test_drops_jobs_outside_israel():
    jobs = make_fetcher(lambda r: answer([job("1"), job("2", country="USA")], 2)).fetch()

    assert [j.external_id for j in jobs] == ["1"]


@pytest.mark.parametrize("text, expected", [
    ("December  3, 2026", datetime(2026, 12, 3, tzinfo=timezone.utc)),   # two spaces: real
    ("November 26, 2026", datetime(2026, 11, 26, tzinfo=timezone.utc)),
    ("yesterday", None),
    (None, None),
])
def test_reads_amazon_dates(text, expected):
    assert _parse_date(text) == expected


def test_error_in_the_answer_fails_loudly():
    with pytest.raises(FetchError, match="site returned an error"):
        make_fetcher(lambda r: answer([], 0, error="bad request")).fetch()


def test_changed_format_fails_loudly():
    with pytest.raises(FetchError, match="no 'jobs' list"):
        make_fetcher(lambda r: httpx.Response(200, json={"results": []})).fetch()


def test_job_missing_link_fails_loudly():
    bad = job("1")
    del bad["job_path"]

    with pytest.raises(FetchError, match="job_path"):
        make_fetcher(lambda r: answer([bad], 1)).fetch()
