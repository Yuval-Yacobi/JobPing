"""Whole-run tests: fake sites + real (in-memory) database + fake email."""

from datetime import datetime, timedelta, timezone

import pytest

from jobping.fetchers.base import Fetcher, FetchError
from jobping.main import run_once
from jobping.messages import Message
from jobping.models import JobPosting
from jobping.notifier import Notifier, NotifyError
from jobping.relevance import RelevanceFilter
from jobping.repository import Repository

NAMES = {"intel": "Intel", "nvidia": "NVIDIA"}


class FakeFetcher(Fetcher):
    """A 'site' whose jobs (or failure) the test controls."""

    def __init__(self, company: str) -> None:
        super().__init__(company)
        self.jobs: list[JobPosting] = []
        self.error: Exception | None = None

    def fetch(self) -> list[JobPosting]:
        if self.error:
            raise self.error
        return list(self.jobs)


class FakeNotifier(Notifier):
    """Collects messages instead of emailing them. Can be told to fail."""

    def __init__(self) -> None:
        self.sent: list[Message] = []
        self.broken = False

    def send(self, message: Message) -> None:
        if self.broken:
            raise NotifyError("no internet")
        self.sent.append(message)

    def subjects(self) -> list[str]:
        return [m.subject for m in self.sent]


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)   # every call is a little later, like real time
        return self.now


def job(external_id: str, title: str = "Software Student", company: str = "intel") -> JobPosting:
    return JobPosting(company, external_id, title, "Israel, Haifa", f"https://x/{external_id}")


@pytest.fixture
def world():
    """Everything a run needs, with fakes for the outside world."""
    rules = RelevanceFilter(["student", "intern"], ["software", "data"], ["senior"])
    with Repository(":memory:", clock=Clock()) as repo:
        intel, nvidia, notifier = FakeFetcher("intel"), FakeFetcher("nvidia"), FakeNotifier()

        class World:
            pass

        w = World()
        w.repo, w.intel, w.nvidia, w.notifier = repo, intel, nvidia, notifier
        w.run = lambda: run_once([intel, nvidia], rules, repo, notifier, NAMES)
        yield w


def test_first_run_of_several_companies_sends_one_combined_email(world):
    world.intel.jobs = [job("A"), job("B", "Data Intern"), job("C", "Chef")]

    world.run()

    assert world.notifier.subjects() == ["[JobPing] Now watching 2 new companies, 2 relevant jobs open"]
    body = world.notifier.sent[0].body
    assert "Intel - relevant jobs open right now:" in body and "Data Intern" in body
    assert "No relevant jobs right now at:\nNVIDIA" in body
    assert world.repo.pending_alerts() == []          # both summaries marked as sent


def test_combined_email_failure_keeps_all_its_summaries_pending(world):
    world.notifier.broken = True
    world.run()

    assert len(world.repo.pending_alerts()) == 2      # both retried next run
    world.notifier.broken = False
    world.run()
    assert world.notifier.subjects() == ["[JobPing] Now watching 2 new companies, 0 relevant jobs open"]


def test_new_relevant_job_after_first_run_sends_one_email(world):
    world.intel.jobs = [job("A")]
    world.run()
    world.notifier.sent.clear()

    world.intel.jobs = [job("A"), job("NEW", "Data Student"), job("X", "Senior Data Engineer")]
    report = world.run()

    assert world.notifier.subjects() == ["[JobPing] Intel: Data Student (Haifa)"]
    assert report.new_jobs == 2 and report.new_relevant_jobs == 1


def test_nothing_new_means_no_email(world):
    world.intel.jobs = [job("A")]
    world.run()
    world.notifier.sent.clear()

    world.run()

    assert world.notifier.sent == []


def test_one_broken_company_does_not_stop_the_others(world):
    world.intel.error = RuntimeError("bug in adapter")
    world.nvidia.jobs = [job("N1", company="nvidia")]

    report = world.run()

    assert report.companies_failed == 1 and report.companies_ok == 1
    assert "[JobPing] NVIDIA: now watching, 1 relevant job open" in world.notifier.subjects()


def test_first_run_is_still_first_after_a_failed_run(world):
    world.intel.error = FetchError("HTTP 503")
    world.run()
    world.intel.error = None
    world.intel.jobs = [job("A")]
    world.notifier.sent.clear()

    world.run()

    assert "[JobPing] Intel: now watching, 1 relevant job open" in world.notifier.subjects()


def test_three_failures_in_a_row_send_exactly_one_health_email(world):
    world.intel.jobs = [job("A")]
    world.run()                                   # ok
    world.intel.error = FetchError("HTTP 503")

    for _ in range(5):                            # 5 failed runs in a row
        world.run()

    health = [s for s in world.notifier.subjects() if "PROBLEM" in s]
    assert health == ["[JobPing] PROBLEM: Intel could not be checked"]


def test_recovery_after_a_problem_sends_one_recovered_email(world):
    world.intel.jobs = [job("A")]
    world.run()                                   # ok
    world.intel.error = FetchError("HTTP 429")
    for _ in range(3):
        world.run()                               # 3 failures → PROBLEM email
    world.intel.error = None
    world.notifier.sent.clear()

    world.run()                                   # working again
    world.run()                                   # still working: no second email

    assert world.notifier.subjects() == ["[JobPing] RECOVERED: Intel is working again"]


def test_no_recovered_email_without_a_problem_email(world):
    world.intel.jobs = [job("A")]
    world.run()
    world.intel.error = FetchError("HTTP 503")
    world.run()                                   # only 1 failure: no PROBLEM email
    world.intel.error = None
    world.notifier.sent.clear()

    world.run()

    assert world.notifier.sent == []


def test_sudden_drop_to_zero_sends_health_email(world):
    world.intel.jobs = [job(str(i)) for i in range(10)]
    world.run()
    world.intel.jobs = []

    world.run()
    world.run()                                   # still zero: no second email

    health = [s for s in world.notifier.subjects() if "PROBLEM" in s]
    assert health == ["[JobPing] PROBLEM: Intel could not be checked"]

    world.intel.jobs = [job("back")]              # jobs are back → recovered
    world.run()
    assert world.notifier.subjects()[-1] == "[JobPing] RECOVERED: Intel is working again"


def test_failed_email_is_retried_next_run(world):
    world.intel.jobs = [job("A")]
    world.run()
    world.notifier.sent.clear()

    world.intel.jobs = [job("A"), job("NEW")]
    world.notifier.broken = True
    report = world.run()
    assert report.emails_failed == 1 and world.notifier.sent == []

    world.notifier.broken = False
    world.run()                                   # the job is no longer new...
    assert world.notifier.subjects() == ["[JobPing] Intel: Software Student (Haifa)"]  # ...but the email still arrives
