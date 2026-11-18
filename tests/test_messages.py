from datetime import datetime, timezone

from jobping.messages import combined_summary_message, health_message, job_message, summary_message
from jobping.models import JobPosting, Run


def make_job(**changes) -> JobPosting:
    fields = dict(
        company="nvidia",
        external_id="JR1",
        title="Software Student",
        location="Israel, Yokneam",
        url="https://example.com/JR1",
    )
    fields.update(changes)
    return JobPosting(**fields)


def test_job_subject_matches_the_agreed_format():
    # ADR-003, Q-B
    assert job_message(make_job(), "NVIDIA").subject == "[JobPing] NVIDIA: Software Student (Yokneam)"


def test_job_subject_is_one_clean_line():
    job = make_job(title="Practical  Student -\n Kiryat Gat", location="2 Locations")
    assert job_message(job, "Intel").subject == "[JobPing] Intel: Practical Student - Kiryat Gat (2 Locations)"


def test_job_body_has_link_and_israel_time():
    posted = datetime(2026, 11, 3, 5, 15, tzinfo=timezone.utc)   # 07:15 in Israel (winter, UTC+2)
    body = job_message(make_job(posted_at=posted), "NVIDIA").body

    assert "https://example.com/JR1" in body
    assert "03 Nov 2026, 07:15" in body


def test_job_body_without_date_has_no_posted_line():
    assert "Posted" not in job_message(make_job(), "NVIDIA").body


def test_summary_lists_every_job():
    jobs = [make_job(external_id="A", title="Data Student"), make_job(external_id="B", title="SW Intern")]
    message = summary_message("NVIDIA", jobs)

    assert message.subject == "[JobPing] NVIDIA: now watching, 2 relevant jobs open"
    assert "Data Student" in message.body and "SW Intern" in message.body


def test_summary_with_no_jobs():
    message = summary_message("Intel", [])

    assert message.subject == "[JobPing] Intel: now watching, 0 relevant jobs open"
    assert "No relevant jobs" in message.body


def test_summary_with_one_job_says_job_not_jobs():
    assert summary_message("Intel", [make_job()]).subject.endswith("1 relevant job open")


def test_combined_summary_lists_companies_with_jobs_first():
    message = combined_summary_message([
        ("Wiz", []),
        ("Cato Networks", [make_job(title="SW Student", location="Tel Aviv")]),
        ("Axonius", []),
    ])

    assert message.subject == "[JobPing] Now watching 3 new companies, 1 relevant job open"
    body = message.body
    assert body.index("Cato Networks - relevant jobs") < body.index("No relevant jobs right now at:")
    assert "Axonius, Wiz" in body                     # alphabetical


def test_health_message_shows_errors():
    runs = [
        Run(id=2, company="nvidia", kind="regular", status="failed",
            started_at=datetime(2026, 11, 18, 9, 20, tzinfo=timezone.utc),
            jobs_fetched=None, error_message="HTTP 503"),
        Run(id=1, company="nvidia", kind="regular", status="ok",
            started_at=datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc),
            jobs_fetched=390, error_message=None),
    ]
    message = health_message("NVIDIA", runs)

    assert message.subject == "[JobPing] PROBLEM: NVIDIA could not be checked"
    assert "18 Nov 2026, 11:20: FAILED - HTTP 503" in message.body
    assert "390 jobs found" in message.body
