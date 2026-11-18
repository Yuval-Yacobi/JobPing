"""One complete JobPing run: fetch → filter → save → alert, then exit.

Design: docs/data-model.md §4 (the run, step by step) and ADR-004 ("run once,
then exit"; Task Scheduler starts it every 20 minutes).

Run it (from the project folder, with the virtual environment's Python):
    python -m jobping              (with a random start delay)
    python -m jobping --no-jitter  (start immediately)
"""

import argparse
import logging
import random
import sys
import time
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path

from jobping.fetchers.base import Fetcher
from jobping.fetchers.client import make_client
from jobping.fetchers.registry import company_names, load_fetchers
from jobping.messages import (
    Message,
    combined_summary_message,
    health_message,
    job_message,
    recovered_message,
    summary_message,
)
from jobping.models import Alert
from jobping.notifier import EmailNotifier, Notifier, NotifyError
from jobping.relevance import RelevanceFilter
from jobping.repository import Repository

# All paths are relative to the project folder, so the program works no matter
# which folder it's started from (Task Scheduler starts it elsewhere).
ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "jobping.db"
LOG_PATH = ROOT / "logs" / "jobping.log"
COMPANIES_FILE = ROOT / "config" / "companies.yaml"
RELEVANCE_FILE = ROOT / "config" / "relevance.yaml"
ENV_FILE = ROOT / ".env"

MAX_JITTER_SECONDS = 120          # random start delay, so requests aren't at exact times (ADR-001)
FAILURES_BEFORE_HEALTH_ALERT = 3  # FR-8, ADR-001 Q-B
MIN_JOBS_FOR_DROP_CHECK = 5       # "dropped to zero" only counts if there were at least this many

log = logging.getLogger("jobping")


@dataclass
class RunReport:
    """Counts for the log line at the end of a run (NFR-8)."""

    companies_ok: int = 0
    companies_failed: int = 0
    new_jobs: int = 0
    new_relevant_jobs: int = 0
    emails_sent: int = 0
    emails_failed: int = 0

    @property
    def ok(self) -> bool:
        return self.companies_failed == 0 and self.emails_failed == 0


# --- The run ----------------------------------------------------------------------

def run_once(
    fetchers: list[Fetcher],
    rules: RelevanceFilter,
    repo: Repository,
    notifier: Notifier,
    names: dict[str, str],
) -> RunReport:
    report = RunReport()
    for fetcher in fetchers:
        check_company(fetcher, rules, repo, report)
        if needs_health_alert(repo, fetcher.company):
            repo.add_alert("health", fetcher.company)
        elif needs_recovery_alert(repo, fetcher.company):
            repo.add_alert("recovered", fetcher.company)
    send_pending_alerts(repo, notifier, names, report)
    return report


def check_company(fetcher: Fetcher, rules: RelevanceFilter, repo: Repository, report: RunReport) -> None:
    """Fetch one company and save its jobs. Never raises: one broken company
    must not stop the others (NFR-4)."""
    company = fetcher.company
    first_run = not repo.has_successful_run(company)   # FR-7
    run_id = repo.start_run(company)

    try:
        jobs = fetcher.fetch()
    except Exception as error:   # FetchError, but also any unexpected bug in an adapter
        repo.fail_run(run_id, f"{type(error).__name__}: {error}")
        report.companies_failed += 1
        log.warning("%s: fetch FAILED: %s", company, error)
        return

    new_jobs = new_relevant = 0
    for job in jobs:
        relevant = rules.is_relevant(job.title)
        # On the first run, jobs are saved silently; one summary email replaces them (FR-7).
        if repo.save_job(job, is_relevant=relevant, create_alert=relevant and not first_run):
            new_jobs += 1
            new_relevant += relevant
    if first_run:
        repo.add_alert("summary", company)

    repo.finish_run(run_id, jobs_fetched=len(jobs), new_jobs=new_jobs)
    report.companies_ok += 1
    report.new_jobs += new_jobs
    report.new_relevant_jobs += new_relevant
    log.info("%s: %d jobs, %d new, %d new relevant%s",
             company, len(jobs), new_jobs, new_relevant, " (first run)" if first_run else "")


def needs_health_alert(repo: Repository, company: str) -> bool:
    """Is a company's site broken (FR-8)? True only when a problem STARTS,
    so you get one email per problem, not one every 20 minutes."""
    runs = repo.recent_runs(company, limit=FAILURES_BEFORE_HEALTH_ALERT + 1)   # newest first

    # Rule 1: the last 3 runs all failed, and the run before them did not.
    latest = runs[:FAILURES_BEFORE_HEALTH_ALERT]
    if len(latest) == FAILURES_BEFORE_HEALTH_ALERT and all(r.status == "failed" for r in latest):
        before = runs[FAILURES_BEFORE_HEALTH_ALERT] if len(runs) > FAILURES_BEFORE_HEALTH_ALERT else None
        return before is None or before.status != "failed"

    # Rule 2: the site suddenly returned 0 jobs, after returning many.
    if runs and runs[0].status == "ok" and runs[0].jobs_fetched == 0:
        previous_ok = next((r for r in runs[1:] if r.status == "ok"), None)
        return previous_ok is not None and previous_ok.jobs_fetched >= MIN_JOBS_FOR_DROP_CHECK

    return False


def needs_recovery_alert(repo: Repository, company: str) -> bool:
    """Is a company working again after a PROBLEM email?

    True when the latest run succeeded with jobs, and the newest status email for
    this company was a 'health' (problem) one, so every problem email is followed
    by exactly one 'recovered' email.
    """
    latest = repo.recent_runs(company, limit=1)
    return (
        bool(latest)
        and latest[0].status == "ok"
        and (latest[0].jobs_fetched or 0) > 0
        and repo.last_status_alert(company) == "health"
    )


def send_pending_alerts(repo: Repository, notifier: Notifier, names: dict[str, str], report: RunReport) -> None:
    """Send every pending alert, including ones that failed in earlier runs.

    Several first-run summaries at once (e.g. many companies added together)
    are combined into ONE email, so the inbox isn't flooded.
    """
    alerts = repo.pending_alerts()
    summaries = [a for a in alerts if a.kind == "summary"]
    emails: list[tuple[Message, list[Alert]]] = []   # each email + the alerts it covers

    if len(summaries) > 1:
        companies = [(names.get(a.company, a.company), repo.relevant_jobs(a.company)) for a in summaries]
        emails.append((combined_summary_message(companies), summaries))
        alerts = [a for a in alerts if a.kind != "summary"]
    emails += [(build_message(a, names.get(a.company, a.company), repo), [a]) for a in alerts]

    for message, covered in emails:
        try:
            notifier.send(message)
        except NotifyError as error:
            for alert in covered:
                repo.mark_alert_failed(alert.id, str(error))   # stays pending → retried next run
            report.emails_failed += 1
            log.warning("email FAILED (%s): %s", message.subject, error)
            continue
        for alert in covered:
            repo.mark_alert_sent(alert.id)
        report.emails_sent += 1
        log.info("email sent: %s", message.subject)


def build_message(alert: Alert, company_name: str, repo: Repository) -> Message:
    match alert.kind:
        case "job":
            return job_message(alert.job, company_name)
        case "summary":
            return summary_message(company_name, repo.relevant_jobs(alert.company))
        case "health":
            return health_message(company_name, repo.recent_runs(alert.company, limit=5))
        case "recovered":
            return recovered_message(company_name, repo.recent_runs(alert.company, limit=1)[0])
        case _:
            raise ValueError(f"unknown alert kind: {alert.kind}")


# --- Program entry point --------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobping", description="Check careers sites once.")
    parser.add_argument("--no-jitter", action="store_true", help="start immediately (no random delay)")
    args = parser.parse_args(argv)

    setup_logging()
    try:
        if not args.no_jitter:
            time.sleep(random.uniform(0, MAX_JITTER_SECONDS))

        rules = RelevanceFilter.from_yaml(RELEVANCE_FILE)
        names = company_names(COMPANIES_FILE)
        notifier = EmailNotifier.from_env(ENV_FILE)
        with make_client() as client, Repository(DB_PATH) as repo:
            report = run_once(load_fetchers(COMPANIES_FILE, client), rules, repo, notifier, names)
    except Exception:
        log.exception("run CRASHED")   # writes the full error to the log
        return 2

    log.info("run finished: %d companies ok, %d failed, %d new relevant jobs, %d emails sent, %d failed",
             report.companies_ok, report.companies_failed, report.new_relevant_jobs,
             report.emails_sent, report.emails_failed)
    return 0 if report.ok else 1


def setup_logging() -> None:
    """Log to logs/jobping.log (max 4 x 1 MB, so it can't fill the disk) and to the screen."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.INFO)
    log.handlers.clear()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    file_handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(formatter)
    log.addHandler(file_handler)

    if sys.stderr is not None:   # no screen when started by Task Scheduler (pythonw)
        screen = logging.StreamHandler()
        screen.setFormatter(formatter)
        log.addHandler(screen)
