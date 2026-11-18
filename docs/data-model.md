# JobPing — Data Model

- **Status:** Accepted (v1)
- **Date:** 2026-11-11
- **Related:** [requirements.md](requirements.md), [ADR-001](adr/001-data-fetching-strategy.md)

> Types below are generic (`TEXT`, `INTEGER`, `TIMESTAMP`, `BOOLEAN`). The exact SQL dialect depends on the database chosen in ADR-002.

## 1. What the system must remember

| Requirement | So we must store... | Table |
|---|---|---|
| FR-4: detect new jobs | every job ever seen | `jobs` |
| FR-6: never alert twice; don't lose alerts | which emails were sent, pending or failed | `alerts` |
| FR-7: summary email on first run | whether a company has been fetched successfully before | `runs` |
| FR-8: detect broken adapters | the result of every fetch run | `runs` |
| Workday has no real posting date | when JobPing first saw each job | `jobs.first_seen_at` |

## 2. Entity overview

```
┌──────────┐ 1      0..* ┌──────────┐
│   jobs   │─────────────│  alerts  │
└──────────┘             └──────────┘
                          (job alerts point at a job;
┌──────────┐              summary & health alerts don't)
│   runs   │
└──────────┘
```

Companies are **not** a table. They live in the config file (ADR-001). Tables refer to a company by its config key, e.g. `"intel"`. See D2.

## 3. Tables

### 3.1 `jobs`: every posting JobPing has ever seen

| Column | Type | Null? | Description |
|---|---|---|---|
| `id` | INTEGER | no | Primary key (surrogate, auto-increment) |
| `company` | TEXT | no | Config key: `intel`, `nvidia`, `microsoft` |
| `external_id` | TEXT | no | The site's job ID (`JR0281401`, `200062916`) |
| `title` | TEXT | no | Job title as shown on the site |
| `location` | TEXT | no | e.g. `Israel, Haifa` |
| `url` | TEXT | no | Direct link to the job |
| `posted_at` | TIMESTAMP (UTC) | **yes** | Real posting time if the site provides it (Microsoft). NULL for Workday |
| `first_seen_at` | TIMESTAMP (UTC) | no | When JobPing first saw this job. Set once, never changed |
| `last_seen_at` | TIMESTAMP (UTC) | no | Updated on every run where the job still appears |
| `is_relevant` | BOOLEAN | no | Result of the relevance rules (requirements §5) |

**Constraints and indexes**
- `PRIMARY KEY (id)`
- `UNIQUE (company, external_id)`: the database itself guarantees one row per real job, which is the basis of FR-6.

**Why a surrogate `id` *and* a natural key?** `(company, external_id)` identifies the job in the real world. `id` is a short, stable number for other tables (`alerts.job_id`) to reference. Using both is standard practice.

### 3.2 `alerts`: every email JobPing intends to send

| Column | Type | Null? | Description |
|---|---|---|---|
| `id` | INTEGER | no | Primary key |
| `kind` | TEXT | no | `job` (FR-5), `summary` (FR-7), `health` (FR-8) or `recovered` ("working again", schema v2) |
| `job_id` | INTEGER | **yes** | FK → `jobs.id`. Set only when `kind = 'job'` |
| `company` | TEXT | no | Which company this alert is about |
| `status` | TEXT | no | `pending` → `sent`, or `failed` (after 5 failed send attempts, `MAX_SEND_ATTEMPTS`) |
| `attempts` | INTEGER | no | Number of send attempts (starts at 0) |
| `created_at` | TIMESTAMP (UTC) | no | When the alert was created |
| `sent_at` | TIMESTAMP (UTC) | yes | When the email was sent successfully |
| `last_error` | TEXT | yes | Error text from the last failed attempt |

**Constraints**
- `FOREIGN KEY (job_id) REFERENCES jobs(id)`
- `UNIQUE (job_id)` where `kind = 'job'`: at most one job alert per job (FR-6).
- `CHECK (kind <> 'job' OR job_id IS NOT NULL)`: a job alert must point at a job.

### 3.3 `runs`: one row per fetch attempt per company

| Column | Type | Null? | Description |
|---|---|---|---|
| `id` | INTEGER | no | Primary key |
| `company` | TEXT | no | Config key |
| `kind` | TEXT | no | `regular` or `full_scan` (Intel's daily check, ADR-001 §3.3) |
| `started_at` | TIMESTAMP (UTC) | no | |
| `finished_at` | TIMESTAMP (UTC) | yes | NULL while the run is still going, or if it crashed |
| `status` | TEXT | no | `running`, `ok` or `failed` |
| `jobs_fetched` | INTEGER | yes | Postings returned by the site |
| `new_jobs` | INTEGER | yes | Postings not seen before |
| `error_message` | TEXT | yes | Why the run failed |

**Index:** `(company, started_at)`, for fast "latest runs for company X" queries.

## 4. How the tables are used: one run, step by step

```
1. INSERT runs (company, status='running')
2. Fetch postings from the site (ADR-001 adapter)
   └─ on error → UPDATE runs SET status='failed', error_message=...  → go to 6
3. Is this the company's first successful run?  (no earlier run with status='ok')
4. For each posting:
     ├─ already in jobs?  → UPDATE last_seen_at
     └─ new?              → INSERT jobs (first_seen_at = now, is_relevant = rules(title))
                            └─ if relevant AND not first run → INSERT alerts (kind='job', status='pending')
   If first run → INSERT ONE alerts (kind='summary', status='pending')
5. UPDATE runs SET status='ok', jobs_fetched, new_jobs, finished_at
6. Health check (FR-8): last 3 runs all failed, or jobs_fetched dropped to 0
   └─ if so → INSERT alerts (kind='health', status='pending')
7. Send every alert with status='pending' (including ones left over from earlier runs)
     ├─ success → status='sent', sent_at=now
     └─ failure → attempts += 1, last_error=...  (stays pending; retried next run)
```

**Atomicity:** in step 4, saving a new job and creating its pending alert happen in **one transaction**. Either both are saved or neither is, so a crash can never leave a job seen but its alert lost.

**Delivery guarantee: at-least-once.** Emails are sent *after* the alert is saved and marked `sent` *after* success. A crash between sending and marking can cause a rare duplicate email, but never a lost alert. A duplicate email is acceptable; a missed job is not.

## 5. Example queries

```sql
-- Is this job new?  (FR-4)
SELECT id FROM jobs WHERE company = :company AND external_id = :external_id;

-- First successful run for this company?  (FR-7)
SELECT COUNT(*) FROM runs WHERE company = :company AND status = 'ok';

-- Last 3 runs all failed?  (FR-8)
SELECT status FROM runs WHERE company = :company AND kind = 'regular'
ORDER BY started_at DESC LIMIT 3;

-- Alerts still to send (including retries)
SELECT * FROM alerts WHERE status = 'pending' ORDER BY created_at;
```

## 6. Design decisions

| # | Decision | Alternative rejected | Why |
|---|---|---|---|
| D1 | Store **all** jobs, with an `is_relevant` flag | Store only relevant jobs | If keywords change later, old jobs aren't mistaken for new ones (no email flood). Data size is tiny (a few thousand rows). |
| D2 | Companies live in the **config file**; tables store the company key as text | A `companies` table | One source of truth. A table would duplicate the config and could get out of sync. Can be revisited if companies become user-editable. |
| D3 | **No job description** in v1 | Store it | Workday needs an extra request per job (more load, NFR-2). The title and link are enough for the email. |
| D4 | All timestamps in **UTC**; convert to Israel time only when writing the email | Store local time | Avoids daylight-saving bugs. This is the industry standard. |
| D5 | **Separate `alerts` table** with a status | A `was_alerted` column on `jobs` | Separates "seen" from "alerted", so a failed email is retried, not lost. Gives at-least-once delivery. |
| D6 | One `alerts` table with a `kind` column for job, summary and health emails | A separate table per email type | All emails share the same send/retry logic. Health alerts are recorded so they aren't re-sent on every run. |

| D7 | `recovered` alert after a `health` alert (schema **v2**, 2026-11-18) | No follow-up email | After a PROBLEM email, the user should know when the company works again. Rule: the newest status alert is `health` and the latest run succeeded with jobs → one `recovered` email. Added by a **migration** (`migrations/002_...sql`), which keeps existing data. |

## 7. Open / future

- **Keyword change policy:** when the relevance rules change, should already-stored jobs that become relevant trigger alerts, a one-off summary, or nothing? Decide when this feature is built.
- **Health-alert repeat policy:** ✅ decided in implementation: one `health` email when a problem **starts**, and one `recovered` email when it ends (no repeats in between).
- **Data retention:** delete jobs not seen for N months? Not needed at v1 scale.
