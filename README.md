# JobPing

**Get an email within ~20 minutes when a tech company in Israel posts a student job in your field.**

JobPing watches the careers sites of **107 tech companies** hiring in Israel, from Intel, Apple,
Amazon, NVIDIA and Mobileye to Wiz, Monday.com, Fiverr, SolarEdge and startups like VAST Data,
DriveNets, AI21 Labs and Upwind. Every 20 minutes it checks for
new postings, keeps only **student / intern** jobs in **software, hardware, data, algorithms,
verification...**, and emails each new match with a direct link. Student positions fill fast,
and applying early matters.

```
[JobPing] Marvell: Design Verification Intern (Yokneam)

New job at Marvell
Title:    Design Verification Intern
Location: Yokneam
Link:     https://marvell.wd1.myworkdayjobs.com/MarvellCareers/job/...
```

---

## How it works

```
 Task Scheduler (every 20 min) ──► python -m jobping  (one run, then exit)
                                         │
     config/companies.yaml ──► one adapter per hiring PLATFORM, configured per company
                                         │
     ┌───────────┬────────────┬─────────┼─────────┬───────────┬──────────┐
  Workday    Greenhouse     Comeet      Ashby     Lever     Eightfold
 (Intel,     (Wiz, JFrog,  (Fiverr,   (Monday,  (Mobileye, (Amdocs,
  NVIDIA..)   Cato, ...)   VAST, ...) Lemonade) Cloudinary)  HP)
     └───────────┴────────────┴─────────┼─────────┴───────────┴──────────┘
                                         ▼
                     JobPosting: one shared format for every site
                                         ▼
          Relevance filter (keywords) ──► SQLite (is it new?) ──► Email (Gmail)
```

1. **Fetch:** each company is checked through the JSON API behind its careers site.
   Most companies use one of a few hiring platforms, so **one adapter covers many
   companies**, and adding a company on a supported platform is **config only**.
2. **Normalize:** every site's format is converted into one `JobPosting` model, so the
   rest of the system never knows which site a job came from.
3. **Filter:** a title is relevant if it has a *level* word (student, intern...) **and** a
   *field* word (software, SW, hardware, data, algorithm, verification...), and no excluded word
   (senior, manager...). Whole-word, case-insensitive regex; the keywords live in
   `config/relevance.yaml`.
4. **Detect new jobs:** SQLite with `UNIQUE(company, external_id)`. "New" = the insert succeeded.
5. **Alert:** one plain-text email per new relevant job, through a dedicated Gmail account.

## Coverage

| Platform | API | Companies |
|---|---|---|
| **Greenhouse** | official public API | 41: Wiz, AppsFlyer, Payoneer, JFrog, Riskified, Taboola, NICE, Playtika, Lightricks, Teads, Cato Networks, Similarweb, SentinelOne, Gong, Navan, Via, Apiiro, Cymulate, Eleos Health, ... |
| **Comeet** | documented Careers API | 44: Fiverr, SolarEdge, VAST Data, DriveNets, Quantum Machines, Rapyd, Coralogix, Checkmarx, INFINIDAT, Samsung R&D Israel, Claroty, Upwind, Silverfort, AI21 Labs, Port, ... |
| **Workday** | the careers site's JSON API | 9: Intel, NVIDIA, Salesforce, Marvell, Applied Materials, KLA, Cadence, Palo Alto Networks (+CyberArk), Philips |
| **Ashby** | official public API | 6: Monday.com, Lemonade, Moon Active, HoneyBook, Snowflake, Redis |
| **Lever** (global + EU) | official public API | 2: Mobileye, Cloudinary |
| **Own site** | data embedded in the search page / the JSON behind it | 2: Apple, Amazon (Google is skipped on purpose: its robots.txt disallows its job results) |
| **Eightfold** | the careers site's JSON API | 2: Amdocs, HP (Microsoft, Qualcomm configured but disabled: they block automated clients) |
| **Phenom** | data embedded in the search page | 1: Cisco |

**The full list of companies:** [`docs/companies.md`](docs/companies.md) (generated from the config).
How each company's platform was identified is documented in [`docs/research/`](docs/research/).

## Reliability: what happens when things go wrong

| Situation | Behavior |
|---|---|
| A site is slow or says "too many requests" | Timeout + **retry with exponential back-off**; honors `Retry-After` |
| One company's site fails | Recorded, and **every other company continues** |
| A company fails 3 runs in a row, or suddenly returns 0 jobs | One **PROBLEM** email; one **RECOVERED** email when it works again |
| A site changes its format | Detected (**fail loudly**) instead of silently returning nothing |
| One malformed posting in an otherwise fine response | **Skipped and logged**; fails only if most postings are unreadable |
| A typo in `companies.yaml` | Only that company fails, with a clear message |
| Sending an email fails | The alert stays pending and is **retried next run** (at-least-once delivery) |
| First run for a company | One summary email instead of dozens; companies added together share one email |
| The PC was off | Nothing is lost: new jobs are found on the next run |

## Design and documentation

Every technical decision was discussed and written down **before** coding:

| Document | Content |
|---|---|
| [Requirements](docs/requirements.md) | Functional and non-functional requirements |
| [Data model](docs/data-model.md) | Tables, the run step by step, design decisions (e.g. why alerts are separate from jobs) |
| [ADR-001: Data fetching](docs/adr/001-data-fetching-strategy.md) | JSON APIs vs. HTML scraping vs. headless browser; adapters + normalization |
| [ADR-002: Database](docs/adr/002-database-choice.md) | SQLite vs. PostgreSQL vs. MongoDB, and the migration path |
| [ADR-003: Email](docs/adr/003-email-sending.md) | Gmail SMTP with an App Password from a dedicated account |
| [ADR-004: Hosting](docs/adr/004-hosting.md) | Own PC first, cloud later; "run once, then exit" |
| [Code guide](docs/code-guide.md) | Every file and function, the data structures used and why, and a glossary |

## Tech stack

**Python 3.14**: `httpx` (HTTP), `sqlite3` (database, hand-written SQL behind a repository
layer, with schema migrations), `smtplib` (email), `PyYAML` (config), `pytest` (171 tests,
fully offline with `httpx.MockTransport`, fake SMTP and in-memory databases).
Runs on Windows Task Scheduler.

## Run it yourself

```powershell
git clone https://github.com/Yuval-Yacobi/JobPing.git
cd JobPing
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

copy .env.example .env      # then fill in: Gmail account, App Password, your email
.venv\Scripts\python.exe -m jobping.notifier          # send a test email
.venv\Scripts\python.exe -m jobping --no-jitter       # one check, right now

powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1   # every 20 minutes
```

Run the tests: `.venv\Scripts\python.exe -m pytest`

To change what counts as relevant, edit `config/relevance.yaml`. To add a company on a
supported platform, add an entry to `config/companies.yaml`.

## Project structure

```
jobping/
  fetchers/       one adapter per platform + shared HTTP client and base class
  models.py       JobPosting, Alert, Run
  relevance.py    keyword filter
  locations.py    "is this location in Israel?"
  repository.py   the only code that talks to the database (+ schema.sql, migrations/)
  messages.py     email text
  notifier.py     sends email
  main.py         one complete run
config/           companies.yaml, relevance.yaml
docs/             requirements, data model, ADRs, research, code guide
tests/            171 tests + real-format API responses (fixtures)
scripts/          Windows Task Scheduler setup
```

## Being a polite client

JobPing identifies itself honestly (`User-Agent: JobPing/0.1 (+this repo)`), prefers the
platforms' **official public APIs** where they exist, sends a few requests per company every
20 minutes with random timing, and backs off when asked. Sites that block automated clients
are left disabled rather than worked around.

## Lessons learned

Real problems found while running JobPing, each fixed and covered by a test:

- **One bad config entry crashed the run for every company.** Now a bad entry fails only its own company.
- **NVIDIA once returned one posting with only an ID**, which made all 389 NVIDIA jobs fail.
  Now the rule is "strict about structure, tolerant about individual records."
- **Research requests caused a temporary block** (HTTP 429) from Workday for the real runs.
  Lesson: research traffic and production traffic share the same allowance.

## Roadmap

- More Comeet companies (each needs its company ID + public token)
- Move from the PC to a free cloud server for true 24/7 (ADR-004, stage 2)
- More channels (Telegram / WhatsApp) through the existing `Notifier` interface
