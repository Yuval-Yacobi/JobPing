from datetime import datetime, timezone

import pytest

from jobping.models import JobPosting


def make_job(**changes) -> JobPosting:
    fields = dict(
        company="intel",
        external_id="JR0281401",
        title="Software Student",
        location="Israel, Haifa",
        url="https://example.com/job/JR0281401",
    )
    fields.update(changes)
    return JobPosting(**fields)


def test_posted_at_is_optional():
    assert make_job().posted_at is None


def test_posted_at_with_timezone_is_accepted():
    when = datetime(2026, 11, 3, 5, 15, tzinfo=timezone.utc)
    assert make_job(posted_at=when).posted_at == when


def test_posted_at_without_timezone_is_rejected():
    with pytest.raises(ValueError):
        make_job(posted_at=datetime(2026, 11, 3, 5, 15))


def test_job_cannot_be_changed_after_creation():
    job = make_job()
    with pytest.raises(AttributeError):
        job.title = "Something else"
