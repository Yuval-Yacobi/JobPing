"""Database tests. Each test gets a fresh, empty in-memory database (fast, isolated)."""

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jobping.models import JobPosting
from jobping.repository import MAX_SEND_ATTEMPTS, Repository


class FakeClock:
    """A clock we control, so tests can check exact times."""

    def __init__(self) -> None:
        self.now = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, minutes: int) -> None:
        self.now += timedelta(minutes=minutes)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def repo(clock) -> Repository:
    with Repository(":memory:", clock=clock) as repository:
        yield repository


def make_job(external_id: str = "JR1", company: str = "intel", **changes) -> JobPosting:
    fields = dict(
        company=company,
        external_id=external_id,
        title="Software Student",
        location="Israel, Haifa",
        url=f"https://example.com/{external_id}",
    )
    fields.update(changes)
    return JobPosting(**fields)


def raw(repo: Repository, sql: str, *params):
    """Read the database directly, to check what was really stored."""
    return repo._conn.execute(sql, params).fetchone()


# --- Schema ---------------------------------------------------------------------

def test_new_database_gets_the_latest_schema_version(repo):
    assert raw(repo, "PRAGMA user_version")[0] == 2


def test_version_1_database_is_upgraded_keeping_its_data(tmp_path):
    # Build a real version-1 database (the schema as it was before 'recovered' existed).
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript((Path(__file__).parent / "fixtures" / "schema_v1.sql").read_text())
    old.execute("INSERT INTO alerts (kind, company, status, created_at)"
                " VALUES ('health', 'intel', 'sent', '2026-11-18T09:00:00Z')")
    old.execute("PRAGMA user_version = 1")
    old.commit()
    old.close()

    with Repository(path) as repo:
        assert raw(repo, "PRAGMA user_version")[0] == 2
        assert raw(repo, "SELECT kind, status FROM alerts")[:] == ("health", "sent")   # data kept
        repo.add_alert("recovered", "intel")                                          # now allowed
        assert repo.last_status_alert("intel") == "recovered"
        # the "one alert per job" rule survived the table rebuild
        assert raw(repo, "SELECT COUNT(*) FROM sqlite_master WHERE name = 'alerts_one_per_job'")[0] == 1


def test_last_status_alert(repo, clock):
    assert repo.last_status_alert("intel") is None
    repo.add_alert("health", "intel")
    clock.advance(minutes=20)
    repo.add_alert("summary", "intel")              # not a status alert: ignored
    assert repo.last_status_alert("intel") == "health"
    clock.advance(minutes=20)
    repo.add_alert("recovered", "intel")
    assert repo.last_status_alert("intel") == "recovered"


def test_reopening_a_database_keeps_its_data(tmp_path):
    path = tmp_path / "data" / "jobping.db"     # folder is created automatically
    with Repository(path) as first:
        first.save_job(make_job(), is_relevant=True, create_alert=False)
    with Repository(path) as second:              # must NOT try to create tables again
        assert len(second.relevant_jobs("intel")) == 1


def test_foreign_keys_are_switched_on(repo):
    assert raw(repo, "PRAGMA foreign_keys")[0] == 1


# --- Jobs -------------------------------------------------------------------------

def test_first_save_is_new_second_is_not(repo):
    assert repo.save_job(make_job(), is_relevant=True, create_alert=False) is True
    assert repo.save_job(make_job(), is_relevant=True, create_alert=False) is False
    assert raw(repo, "SELECT COUNT(*) FROM jobs")[0] == 1


def test_same_id_at_different_companies_are_different_jobs(repo):
    repo.save_job(make_job("123", company="intel"), is_relevant=True, create_alert=False)
    assert repo.save_job(make_job("123", company="nvidia"), is_relevant=True, create_alert=False)


def test_seeing_a_job_again_updates_only_last_seen(repo, clock):
    repo.save_job(make_job(), is_relevant=True, create_alert=False)
    clock.advance(minutes=20)
    repo.save_job(make_job(), is_relevant=True, create_alert=False)

    row = raw(repo, "SELECT first_seen_at, last_seen_at FROM jobs")
    assert row["first_seen_at"] == "2026-11-18T09:00:00Z"
    assert row["last_seen_at"] == "2026-11-18T09:20:00Z"


def test_posted_at_round_trips_as_utc(repo):
    posted = datetime(2026, 11, 3, 5, 15, 12, tzinfo=timezone.utc)
    repo.save_job(make_job(posted_at=posted), is_relevant=True, create_alert=False)

    assert raw(repo, "SELECT posted_at FROM jobs")[0] == "2026-11-03T05:15:12Z"
    assert repo.relevant_jobs("intel")[0].posted_at == posted


def test_relevant_jobs_skips_irrelevant_ones(repo):
    repo.save_job(make_job("A"), is_relevant=True, create_alert=False)
    repo.save_job(make_job("B"), is_relevant=False, create_alert=False)

    assert [j.external_id for j in repo.relevant_jobs("intel")] == ["A"]


# --- Alerts -----------------------------------------------------------------------

def test_new_job_with_alert_creates_one_pending_alert(repo):
    repo.save_job(make_job(), is_relevant=True, create_alert=True)

    alerts = repo.pending_alerts()
    assert len(alerts) == 1
    assert alerts[0].kind == "job"
    assert alerts[0].job == make_job()       # the full job comes back with the alert


def test_seen_job_never_gets_a_second_alert(repo):
    repo.save_job(make_job(), is_relevant=True, create_alert=True)
    repo.save_job(make_job(), is_relevant=True, create_alert=True)   # seen again

    assert len(repo.pending_alerts()) == 1


def test_database_itself_blocks_two_alerts_for_one_job(repo):
    repo.save_job(make_job(), is_relevant=True, create_alert=True)
    job_id = raw(repo, "SELECT id FROM jobs")[0]

    with pytest.raises(sqlite3.IntegrityError):
        repo._conn.execute(
            "INSERT INTO alerts (kind, job_id, company, created_at) VALUES ('job', ?, 'intel', 'x')",
            (job_id,),
        )


def test_database_blocks_alert_for_missing_job(repo):
    with pytest.raises(sqlite3.IntegrityError):     # foreign key
        repo._conn.execute(
            "INSERT INTO alerts (kind, job_id, company, created_at) VALUES ('job', 999, 'intel', 'x')"
        )


def test_database_blocks_job_alert_without_a_job(repo):
    with pytest.raises(sqlite3.IntegrityError):     # CHECK rule
        repo.add_alert("job", "intel")


def test_summary_alert_has_no_job(repo):
    repo.add_alert("summary", "intel")

    alert = repo.pending_alerts()[0]
    assert alert.kind == "summary" and alert.job is None


def test_sent_alert_is_no_longer_pending(repo):
    repo.save_job(make_job(), is_relevant=True, create_alert=True)
    repo.mark_alert_sent(repo.pending_alerts()[0].id)

    assert repo.pending_alerts() == []


def test_failed_send_is_retried_until_max_attempts(repo):
    alert_id = repo.add_alert("summary", "intel")

    for _ in range(MAX_SEND_ATTEMPTS - 1):
        repo.mark_alert_failed(alert_id, "SMTP down")
    assert repo.pending_alerts()[0].attempts == MAX_SEND_ATTEMPTS - 1   # still pending

    repo.mark_alert_failed(alert_id, "SMTP down")
    assert repo.pending_alerts() == []                                  # gave up
    assert raw(repo, "SELECT status FROM alerts")[0] == "failed"


# --- Runs -------------------------------------------------------------------------

def test_first_run_detection(repo):
    assert repo.has_successful_run("intel") is False

    failed = repo.start_run("intel")
    repo.fail_run(failed, "timeout")
    assert repo.has_successful_run("intel") is False    # a failed run doesn't count

    ok = repo.start_run("intel")
    repo.finish_run(ok, jobs_fetched=23, new_jobs=23)
    assert repo.has_successful_run("intel") is True


def test_recent_runs_newest_first_and_by_kind(repo, clock):
    for status in ("ok", "failed", "failed"):
        run_id = repo.start_run("nvidia")
        if status == "ok":
            repo.finish_run(run_id, jobs_fetched=390, new_jobs=0)
        else:
            repo.fail_run(run_id, "HTTP 503")
        clock.advance(minutes=20)
    repo.start_run("nvidia", kind="full_scan")           # must not be mixed in

    runs = repo.recent_runs("nvidia", limit=3)
    assert [r.status for r in runs] == ["failed", "failed", "ok"]
    assert all(r.kind == "regular" for r in runs)
    assert runs[0].error_message == "HTTP 503"
