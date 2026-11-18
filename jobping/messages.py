"""Writes the text of every JobPing email (ADR-003: plain text).

Only builds subject + body. Sending is notifier.py's job.
"""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from jobping.models import JobPosting, Run

ISRAEL_TIME = ZoneInfo("Asia/Jerusalem")
SIGNATURE = "-- JobPing"


@dataclass(frozen=True)
class Message:
    subject: str
    body: str


def job_message(job: JobPosting, company_name: str) -> Message:
    """One new relevant job (FR-5).

    Subject example: [JobPing] NVIDIA: Software Student (Yokneam)
    """
    subject = f"[JobPing] {company_name}: {_one_line(job.title)} ({_city(job.location)})"
    lines = [
        f"New job at {company_name}",
        "",
        f"Title:    {job.title}",
        f"Location: {job.location}",
    ]
    if job.posted_at is not None:
        lines.append(f"Posted:   {_israel_time(job.posted_at)}")
    lines += [f"Link:     {job.url}", "", SIGNATURE]
    return Message(subject, "\n".join(lines))


def summary_message(company_name: str, jobs: list[JobPosting]) -> Message:
    """First run for a company: one email listing the relevant jobs open now (FR-7)."""
    count = len(jobs)
    subject = f"[JobPing] {company_name}: now watching, {count} relevant job{'s' if count != 1 else ''} open"
    lines = [f"JobPing started watching {company_name}.", ""]
    if jobs:
        lines.append("Relevant jobs open right now:")
        for job in jobs:
            lines += ["", f"- {job.title} ({job.location})", f"  {job.url}"]
    else:
        lines.append("No relevant jobs are open right now.")
    lines += ["", "From now on you'll get one email for each new relevant job.", "", SIGNATURE]
    return Message(subject, "\n".join(lines))


def combined_summary_message(companies: list[tuple[str, list[JobPosting]]]) -> Message:
    """Several companies had their first run together: ONE email instead of one each.

    `companies` = [(company name, its relevant open jobs), ...]
    """
    total_jobs = sum(len(jobs) for _, jobs in companies)
    subject = (f"[JobPing] Now watching {len(companies)} new companies, "
               f"{total_jobs} relevant job{'s' if total_jobs != 1 else ''} open")

    with_jobs = sorted((c for c in companies if c[1]), key=lambda c: c[0].lower())
    without_jobs = sorted(name for name, jobs in companies if not jobs)

    lines = [f"JobPing started watching {len(companies)} new companies.", ""]
    for name, jobs in with_jobs:
        lines.append(f"{name} - relevant jobs open right now:")
        for job in jobs:
            lines += [f"- {job.title} ({job.location})", f"  {job.url}"]
        lines.append("")
    if without_jobs:
        lines += ["No relevant jobs right now at:", ", ".join(without_jobs), ""]
    lines += ["From now on you'll get one email for each new relevant job.", "", SIGNATURE]
    return Message(subject, "\n".join(lines))


def health_message(company_name: str, runs: list[Run]) -> Message:
    """A company's site seems broken (FR-8). `runs` = the recent runs, newest first."""
    subject = f"[JobPing] PROBLEM: {company_name} could not be checked"
    lines = [
        f"JobPing has a problem checking {company_name}.",
        "New jobs from this company may be missed until it's fixed.",
        "",
        "Recent checks (newest first):",
    ]
    for run in runs:
        when = _israel_time(run.started_at)
        if run.status == "failed":
            lines.append(f"- {when}: FAILED - {run.error_message}")
        else:
            lines.append(f"- {when}: {run.status}, {run.jobs_fetched} jobs found")
    lines += ["", SIGNATURE]
    return Message(subject, "\n".join(lines))


def recovered_message(company_name: str, latest: Run) -> Message:
    """A company that had a PROBLEM email is working again."""
    subject = f"[JobPing] RECOVERED: {company_name} is working again"
    lines = [
        f"Good news: JobPing can check {company_name} again.",
        "",
        f"Latest check: {_israel_time(latest.started_at)}, {latest.jobs_fetched} jobs found.",
        "Jobs posted while it was failing are still new to JobPing,",
        "so you'll get an email for any relevant one.",
        "",
        SIGNATURE,
    ]
    return Message(subject, "\n".join(lines))


def _city(location: str) -> str:
    """'Israel, Haifa' → 'Haifa'. Anything else (e.g. '2 Locations') stays as is."""
    return location.removeprefix("Israel, ")


def _one_line(text: str) -> str:
    """Collapse spaces and line breaks. A line break in a subject is not allowed."""
    return " ".join(text.split())


def _israel_time(moment: datetime) -> str:
    """UTC → Israel time, for humans (data model D4). e.g. '18 Nov 2026, 11:15'"""
    return moment.astimezone(ISRAEL_TIME).strftime("%d %b %Y, %H:%M")
