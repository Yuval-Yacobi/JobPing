# ADR-004: Where JobPing Runs (Hosting)

- **Status:** Accepted
- **Date:** 2026-11-18
- **Related:** [requirements.md](../requirements.md) (NFR-1, NFR-3), [ADR-002](002-database-choice.md) (SQLite needs a disk that keeps its files)

## Context

- JobPing must run every **15–30 minutes** (NFR-1).
- Budget: **$0** (NFR-3, decided 2026-11-18).
- The SQLite database is a file, so the machine must **keep that file between runs** (ADR-002, Q-C).
- The user's PC is on **most of the day**, but not 24/7.

## Options Considered

| # | Option | Cost | Keeps the database file? | Pros | Cons |
|---|---|---|---|---|---|
| 1 | **User's own PC** (Windows Task Scheduler) | $0 | ✅ | No setup, easy to watch and debug, no sign-ups | Runs only while the PC is on and online |
| 2 | **GitHub Actions** (scheduled workflow) | $0 | ❌ wiped after every run | No server to manage | The database would have to be saved somewhere else after each run (e.g. committed to the repo, which is hacky and makes job data public). Scheduled runs are often delayed. |
| 3 | **Free cloud VM** (e.g. Oracle Cloud Always Free, Google Cloud free tier) | $0 (within limits) | ✅ | Real 24/7 Linux server; a valuable skill to show | Sign-up usually needs a credit card; Linux setup to learn; free-tier rules can change |
| 4 | **Cheap VPS** (paid) | ~$4–6/month | ✅ | Simple, reliable 24/7 server | Not free, so it breaks NFR-3 |

## Decision

**Two stages:**

1. **Now (v1, while building): run on the user's PC** with Windows Task Scheduler.
2. **Later (when v1 works): move to a free cloud VM** (option 3), for true 24/7 running. The provider is chosen at that point, in a follow-up ADR.

### What happens when the PC is off?

Nothing is lost, only delayed. JobPing doesn't watch the sites live. Each run compares what's on the site **now** with what's in the database. So a job posted while the PC was off is found on the **first run after the PC turns on**, and you still get the email.

```
22:00  PC off
02:00  NVIDIA posts "Software Student"
08:00  PC on → JobPing runs → job not in DB → email sent ✅ (late, but not missed)
```

The risk: a job that is posted **and** closed while the PC is off would be missed. That's rare for student positions, which usually stay open for weeks.

### Design rule: "run once, then exit"

JobPing will be a program that **does one full run and then exits**. Something outside it (Task Scheduler now, `cron` on Linux later) starts it every 20 minutes.

- **Easy to move:** the same program works on Windows and Linux. Only the scheduler changes.
- **Robust:** if one run crashes, the next one starts fresh 20 minutes later.
- **Simple:** no long-running process to monitor.

The alternative, a program that runs forever with its own timer loop, was rejected: if it crashes, it stays dead until someone notices.

## Consequences

**Positive**
- $0, nothing to sign up for, and the fastest way to get v1 working.
- Easy debugging: logs and the database file are right on the user's PC.
- "Run once" plus SQLite moves to a Linux server easily: copy the code, set up `cron`.

**Negative / Risks**
- Not true 24/7 in stage 1. Alerts can be delayed while the PC is off. Accepted for v1.
- The broken-site check (FR-8) must not fire just because the PC was off. That's fine here, because no runs means no **failed** runs.
- A Windows sleep mode can stop runs. Task Scheduler must be set to run missed tasks as soon as possible after the PC wakes.
- Stage 2 has its own risks (credit-card sign-up, changing free-tier rules). These are decided later.

## Resolved Questions

| # | Question | Decision |
|---|---|---|
| Q-A | Run interval within 15–30 min? | **Every 20 minutes**, plus the random jitter from ADR-001 |

## Open Questions

| # | Question | Notes |
|---|---|---|
| Q-B | When to move to the cloud (stage 2)? | Postponed. To be discussed after v1 runs on the PC. Suggestion on record: after about a week of reliable running. |
