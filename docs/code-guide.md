# JobPing — Code Guide

A guide to every code file: what it does, what each function does, which data
structures it uses (and why), and the special Python ideas you need to know.

> Kept up to date as the project grows. Last update: 2026-11-18 (build steps 1–6).

## Contents

1. [How the files work together](#1-how-the-files-work-together)
2. [`jobping/models.py`](#2-jobpingmodelspy) — the shared job format
3. [`jobping/relevance.py`](#3-jobpingrelevancepy) — the keyword filter
4. [`jobping/fetchers/base.py`](#4-jobpingfetchersbasepy) — the fetcher template
5. [`jobping/fetchers/client.py`](#5-jobpingfetchersclientpy) — polite HTTP requests
6. [`jobping/fetchers/workday.py`](#6-jobpingfetchersworkdaypy) — the Workday adapter
   - 6b. [`jobping/fetchers/greenhouse.py`](#6b-jobpingfetchersgreenhousepy) — the Greenhouse adapter
   - 6c. [`jobping/locations.py`](#6c-jobpinglocationspy) — "is this location in Israel?"
   - 6d. [`jobping/fetchers/eightfold.py`](#6d-jobpingfetcherseightfoldpy) — the Eightfold adapter
   - 6e. [`jobping/fetchers/lever.py`](#6e-jobpingfetchersleverpy) — the Lever adapter
   - 6f. [`jobping/fetchers/ashby.py`](#6f-jobpingfetchersashbypy) — the Ashby adapter
   - 6g. [`jobping/fetchers/comeet.py`](#6g-jobpingfetcherscomeetpy) — the Comeet adapter
   - 6h. [`jobping/fetchers/apple.py`](#6h-jobpingfetchersapplepy) — the Apple adapter (a company's own site)
   - 6i. [`jobping/fetchers/amazon.py`](#6i-jobpingfetchersamazonpy) — the Amazon adapter (a company's own site)
   - 6j. [`jobping/fetchers/phenom.py`](#6j-jobpingfetchersphenompy) — the Phenom adapter (Cisco)
7. [`jobping/fetchers/registry.py`](#7-jobpingfetchersregistrypy) — builds fetchers from config
8. [`jobping/schema.sql`](#8-jobpingschemasql) — the database tables
9. [`jobping/repository.py`](#9-jobpingrepositorypy) — the only code that talks to the database
10. [`jobping/messages.py`](#10-jobpingmessagespy) — the text of every email
11. [`jobping/notifier.py`](#11-jobpingnotifierpy) — sends email through Gmail
12. [`jobping/main.py` + `__main__.py`](#12-jobpingmainpy--__main__py) — one complete run
13. [`scripts/install_task.ps1`](#13-scriptsinstall_taskps1) — the "alarm clock"
14. [Config files](#14-config-files)
15. [Tests](#15-tests)
16. [Glossary of Python ideas](#16-glossary-of-python-ideas)

---

## 1. How the files work together

```
Task Scheduler (every 20 min) → python -m jobping → main.py runs everything below, once

config/companies.yaml      "watch Intel (Workday) and NVIDIA (Workday)"
        │
        ▼
fetchers/registry.py       reads the list → creates one fetcher per company
        │
        ▼
fetchers/workday.py        reads all pages from the Workday site
        │ uses
        ▼
fetchers/client.py         sends each request politely (timeout, retry, back-off)
        │
        ▼
models.py → JobPosting     every job, in one shared format
        │
        ▼
relevance.py               is this job relevant for me?  (rules from config/relevance.yaml)
        │
        ▼
repository.py              save the job; is it NEW?  → if so, create a pending alert
        │                  (tables defined in schema.sql, stored in SQLite)
        ▼
messages.py                write the email text (subject + body)
        │
        ▼
notifier.py                send it through Gmail (secrets from .env)
```

---

## 2. `jobping/models.py`

### General summary
Defines **`JobPosting`**: the one shared format for a job. Every fetcher converts
its site's data into this format, so the rest of JobPing never needs to know which
site a job came from (ADR-001 §3.2, *normalization*).

### Class: `JobPosting`

| Field | Type | Meaning |
|---|---|---|
| `company` | `str` | config key, e.g. `"intel"` |
| `external_id` | `str` | the site's own job ID, e.g. `"JR0281401"` |
| `title` | `str` | job title |
| `location` | `str` | e.g. `"Israel, Haifa"` |
| `url` | `str` | direct link to the job |
| `posted_at` | `datetime \| None` | real posting time, or `None` if the site gives none (Workday) |

### Functions

| Function | What it does |
|---|---|
| `__post_init__(self)` | Runs automatically right after a `JobPosting` is created. Refuses a `posted_at` date that has **no timezone**, because all times must be UTC (data model D4). |

### Special things to know
- **`@dataclass`** writes the boring code for us: the constructor (`__init__`), how the object prints (`__repr__`) and how two objects are compared (`__eq__`). We only list the fields.
- **`frozen=True`** makes the object **immutable**: it can't be changed after creation (`job.title = "x"` raises an error). This prevents accidental bugs, because a job is a fact we received and should never be edited.
- **`datetime | None`** is a type hint meaning "either a datetime or nothing."
- **`__post_init__`** is a special dataclass hook for checks after creation.

### Class: `Alert` (added in step 4)
One email waiting to be sent: a row of the `alerts` table, returned by the repository.

| Field | Type | Meaning |
|---|---|---|
| `id` | `int` | the alert's ID in the database |
| `kind` | `str` | `"job"`, `"summary"` or `"health"` |
| `company` | `str` | which company it's about |
| `attempts` | `int` | how many times sending already failed |
| `job` | `JobPosting \| None` | the job, only for `kind == "job"` |

### Class: `Run` (added in step 4)
One fetch attempt for one company: a row of the `runs` table, used for the "site is broken" check.

| Field | Type | Meaning |
|---|---|---|
| `id`, `company`, `kind` | `int`, `str`, `str` | which run; `kind` is `"regular"` or `"full_scan"` |
| `status` | `str` | `"running"`, `"ok"` or `"failed"` |
| `started_at` | `datetime` | when it started (UTC) |
| `jobs_fetched` | `int \| None` | how many jobs the site returned |
| `error_message` | `str \| None` | why it failed |

**Why separate classes and not raw database rows?** The rest of JobPing gets clean Python objects and never sees SQL or column names. That's what lets the database be swapped later (ADR-002).

---

## 3. `jobping/relevance.py`

### General summary
Decides whether a job title is relevant (requirements §5):
**relevant = (a "level" word AND a "field" word) and NO "exclude" word.**
The word lists come from `config/relevance.yaml`, so the rules change without code changes.

### Functions

| Function | What it does |
|---|---|
| `_compile(words)` | Turns a list of words into **one regular expression** that finds any of them in a title: case-insensitive, whole words only, optional plural `s`, and a space in a phrase also matches a dash. |
| `RelevanceFilter.__init__(level, field, exclude)` | Checks that `level` and `field` are not empty (fail fast), then compiles the three patterns **once** and stores them. |
| `RelevanceFilter.is_relevant(title)` | The rule: an exclude word → `False`; otherwise `True` only if both a level word and a field word are found. |
| `RelevanceFilter.from_yaml(path)` | Reads the YAML file and creates a filter from it (a *factory method*). |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **list** of words | `level`, `field`, `exclude` | An ordered collection, read from YAML. Simple and natural for "a list of keywords." |
| **compiled regex** (`re.Pattern`) | `self._level`, `self._field`, `self._exclude` | One pattern searches for **all** words of a group in a single pass. Compiling once (in `__init__`) and reusing it is faster than rebuilding it for every title. |
| **dict** | result of `yaml.safe_load` | YAML becomes a dictionary like `{"level": [...], "field": [...]}`: lookup by name. |

### The regular expression, piece by piece
For the level group the pattern is: `\b(?:student|intern|internship)s?\b`

| Piece | Meaning |
|---|---|
| `\b` | word boundary: start or end of a word, so `intern` doesn't match inside `internal` |
| `(?: ... )` | a group of options |
| `a\|b\|c` | `\|` means OR |
| `s?` | an optional `s` (plural) |
| `[\s\-]+` | (inside phrases) one or more spaces or dashes: `full stack` = `Full-Stack` |
| `re.IGNORECASE` | ignore upper/lower case |

### Special things to know
- **`_` at the start of a name** (`_compile`, `self._level`) is a convention: "internal, don't use from outside."
- **`re.escape`** makes special regex characters (like `+` in `c++`) count as normal text. It's a safety step.
- **`@classmethod`**: the method belongs to the class, not to an object. It receives `cls` and is called as `RelevanceFilter.from_yaml(...)`. Used here as a **factory method** that creates an object from a file.
- **`yaml.safe_load`** reads data only. Plain `yaml.load` can run code hidden in a file, so it's a security risk.
- **`with open(...) as f:`** closes the file automatically, even when an error happens.
- **Short-circuit `and`:** if no level word is found, the field search doesn't run at all.
- **Fail fast:** an empty group raises `ValueError` immediately, since otherwise it would match every title.

---

## 4. `jobping/fetchers/base.py`

### General summary
The **template** every fetcher must follow, plus JobPing's own error type for site
failures. This is the **Strategy pattern** from ADR-001: many interchangeable
fetchers behind one common shape.

### Classes and functions

| Name | What it is / does |
|---|---|
| `Fetcher.convert_all(postings, convert)` | **Shared by all adapters.** Converts a site's raw postings with the adapter's `convert` function. A **few** unreadable postings are **skipped and logged**. If **more than half** are unreadable (`MAX_BAD_SHARE = 0.5`), the format probably changed, so it **fails loudly**. Also removes duplicates (by ID). |
| `required(posting, *fields)` | Reads required fields from a raw posting, or raises `FetchError` naming the first missing one. Also refuses something that isn't a dict at all. |
| `parse_iso_time(text)` | `'2026-11-06T10:52:02-05:00'` → UTC datetime; missing, unreadable or no timezone → `None`. Shared by Greenhouse and Ashby. |
| `FetchError` | Our own exception type: "this site failed or returned data we don't understand." Later, the main program catches it per company, so **one broken company never stops the others** (NFR-4). |
| `Fetcher` | The abstract base class for all platform adapters. |
| `Fetcher.__init__(company)` | Stores the company key (`self.company`). |
| `Fetcher.fetch()` | **Abstract**: every child class must implement it. It returns a `list[JobPosting]` or raises `FetchError`. |

### Special things to know
- **Abstract class (`ABC`):** a class that is only a template. You can't create a `Fetcher()` directly, only a concrete child such as `WorkdayFetcher`.
- **`@abstractmethod`:** a method every child **must** write. If a child forgets `fetch()`, Python refuses to create it. This catches mistakes early.
- **Custom exception:** `class FetchError(Exception)` creates a new error type, so code can catch **exactly** site failures and not unrelated bugs.
- **"Strict about structure, tolerant about records" (a real bug, 2026-11-18):** NVIDIA once sent **one** job with only an ID (`{"bulletFields": ["JR2028826"]}`). The first version raised an error for any bad posting, so **all 389 NVIDIA jobs failed** on every run. `convert_all` now skips a few bad records but still fails if most are bad, which is the sign of a real format change. Putting this rule in the **base class** means all adapters behave the same, and it's tested once.
- **`*fields` (in `required`):** collects any number of arguments into a tuple: `required(p, "id", "title")`.
- **Why it matters (interview):** the rest of JobPing calls `fetcher.fetch()` without knowing the platform. Adding a platform never changes the code that uses fetchers. This is the *open/closed principle*: open for extension, closed for modification.

---

## 5. `jobping/fetchers/client.py`

### General summary
Shared, **polite** HTTP behavior for all fetchers (ADR-001 §3.4): an honest
User-Agent, a timeout on every request, and **retries with exponential back-off**
on temporary errors.

### Constants

| Name | Value | Meaning |
|---|---|---|
| `USER_AGENT` | `JobPing/0.1 (+github link)` | Our honest identity in every request |
| `TIMEOUT_SECONDS` | 20 | Give up on a request after 20 seconds |
| `RETRY_STATUSES` | `{429, 500, 502, 503, 504}` | Answers meaning "try again later" |
| `MAX_ATTEMPTS` | 3 | At most 3 tries per request |
| `BASE_DELAY_SECONDS` | 2.0 | First wait: 2s, then 4s (doubles each time) |
| `MAX_RETRY_AFTER_SECONDS` | 60 | Never wait longer than this, whatever the site asks |
| `RATE_LIMIT_WAIT_SECONDS` | 30 | After **429** ("too many requests"), wait 30s, not 2s |
| `RATE_LIMIT_MAX_ATTEMPTS` | 2 | A 429 is retried **once**, so a run where a whole platform blocks us still ends in a few minutes |

### Functions

| Function | What it does |
|---|---|
| `make_client()` | Creates one shared `httpx.Client` with our User-Agent, the timeout, and redirect following. |
| `request_with_retry(client, method, url, sleep=..., **kwargs)` | Sends a request. On no answer (network/timeout) or a "try later" status, it waits and tries again, up to 3 times. Other errors (like 404) → raises `FetchError` immediately. Success → returns the response. |
| `_retry_after(response)` | Reads the site's `Retry-After` header ("wait N seconds"), capped at 60. Returns `None` if there isn't one. |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **set** `{429, 500, ...}` | `RETRY_STATUSES` | We only ask "is this code in the group?" A set answers that instantly (O(1)), and the values have no order or duplicates, which is exactly what a set represents. |
| **dict** of headers | `{"User-Agent": ...}`, `response.headers` | HTTP headers are name → value pairs, which is a dictionary. |

### HTTP status codes

| Code | Meaning | What we do |
|---|---|---|
| 200 | OK | return the response |
| 404 | not found | fail immediately (retrying won't help) |
| 429 | too many requests | wait **30s** (or the site's `Retry-After`), retry **once** |
| 500–504 | temporary server problem | wait 2s, then 4s, retry (up to 3 tries) |

**Why 429 is treated differently (learned the hard way, 2026-11-18):** a 429 means
"you are asking too often." Retrying after 2 seconds only adds more requests. Workday
blocked us several times that day, so a 429 now gets one long pause instead of quick retries.

### Special things to know
- **Exponential back-off:** each wait doubles (2s → 4s). An overloaded site gets more and more breathing room, instead of being hammered.
- **Dependency injection (`sleep` parameter):** normally `time.sleep` (really wait). Tests pass a function that does nothing, so they run instantly. The function receives its tools rather than hard-coding them.
- **`try` / `except httpx.TransportError`:** catches "no answer at all" problems (network down, timeout) and retries them.
- **`raise FetchError(...) from error`:** raises our error type but keeps the original error attached, for debugging.
- **`*` in the parameters:** everything after it must be passed by name (`sleep=...`).
- **`**kwargs`:** collects any extra named arguments (like `json=body`) and passes them on to `client.request(...)`.
- **Constants in CAPITALS:** a convention for values that don't change. Kept at the top so behavior can be tuned in one place.
- **`raise AssertionError("unreachable")`:** the loop always returns or raises before reaching this line. It documents that, and protects us if the loop is ever changed by mistake.

---

## 6. `jobping/fetchers/workday.py`

### General summary
The adapter for companies on **Workday** (Intel, NVIDIA). It reads **all pages** of
jobs (with a polite 1-second pause between pages), checks every answer looks
right, and converts each Workday job into a `JobPosting`. The same code serves
every Workday company; only the config differs.

### Constants

| Name | Value | Meaning |
|---|---|---|
| `PAGE_SIZE` | 20 | jobs per page (Workday's size) |
| `MAX_JOBS` | 2000 | safety stop, so a bug can never loop forever |
| `PAGE_DELAY` | 2.5 | seconds **before every** Workday request, so companies are spaced out too. All Workday companies share **one** rate limit; at 1.0s, 9 companies got us blocked (429). |

### Functions

| Function | What it does |
|---|---|
| `__init__(company, client, *, host, tenant, site, facets, page_size, sleep)` | Stores the settings and builds the two addresses: the API URL (`https://{host}/wday/cxs/{tenant}/{site}/jobs`) and the base URL for job links. |
| `fetch()` | The main loop: reads page after page until a page is empty or the total is reached. Takes `total` from **page 1 only** (a Workday quirk). Pauses between pages. Stops with an error above 2,000 jobs. Then converts **all** collected postings at once with `convert_all` (skips a few bad ones, removes duplicates). |
| `_fetch_page(offset)` | Sends one request (with our filters, page size and starting point). Checks the answer is JSON and contains a `jobPostings` list; otherwise raises `FetchError` (**fail loudly**). |
| `_to_job(posting)` | Translates one Workday job into a `JobPosting`. Takes the ID from `bulletFields[0]`, or from the end of `externalPath` if that's missing. Raises `FetchError` if `title` or `externalPath` is missing. |

### Translation table (Workday → JobPosting)

| Workday field | JobPosting field |
|---|---|
| `bulletFields[0]` (fallback: end of `externalPath`) | `external_id` |
| `title` | `title` |
| `locationsText` | `location` |
| `https://{host}/{site}` + `externalPath` | `url` |
| "Posted 2 Days Ago" (text only) | `posted_at = None` |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **dict** `jobs: dict[str, JobPosting]` (ID → job) | `fetch()` | **Removes duplicates automatically.** If a new job is posted while we page through, the list shifts and a job can appear on two pages. Storing by ID means the second copy simply overwrites the first. Lookup and insert are O(1). A list would keep both copies; a set can't hold a "key → value" pair. |
| **list** | the returned `list(jobs.values())` | The `Fetcher` template promises a list. Order doesn't matter, and the list is easy to loop over. |
| **dict** `facets` | `{"locationHierarchy1": ["<Israel id>"]}` | Exactly the format Workday's API expects for filters: filter name → list of IDs. |
| **dict** `body` | the request sent to Workday | Becomes the JSON body of the request. |

### Special things to know
- **Inheritance:** `class WorkdayFetcher(Fetcher)`, so a WorkdayFetcher *is a* Fetcher and must provide `fetch()`.
- **`super().__init__(company)`:** runs the parent's setup (stores `self.company`).
- **Pagination with `offset`:** 0, 20, 40, ..., like reading a book page by page.
- **`while True` + `break`:** loop until a stopping condition is met inside the loop.
- **Fail loudly:** an unexpected answer raises an error instead of returning 0 jobs. A silent empty result would hide a broken site. Errors make the "site is broken" email (FR-8) possible.
- **f-strings:** `f"https://{host}/..."` inserts variable values into text.
- **`path.rsplit("_", 1)[-1]`:** splits the path at the **last** `_` and takes the part after it (the job ID).

---

## 6b. `jobping/fetchers/greenhouse.py`

### General summary
The adapter for companies on **Greenhouse** (Wiz, AppsFlyer, Payoneer, JFrog,
Riskified, Taboola, NICE). It uses Greenhouse's **official, documented public
API**, made for exactly this. **One request returns all of a company's jobs**
(no paging). Greenhouse has **no Israel filter**, so the adapter keeps only jobs
whose location is in Israel (using `locations.py`).

**Compared with Workday:** simpler (no paging, no facet IDs) and gives a **real
posting date** (`first_published`).

### Functions

| Function | What it does |
|---|---|
| `__init__(company, client, *, board, sleep)` | Builds the API address from the company's **board token** (e.g. `wizinc`). |
| `fetch()` | One GET request. Checks the answer has a `jobs` list (otherwise **fail loudly**). Keeps only Israeli locations, then `convert_all`. |
| `_to_job(posting)` | Translates one Greenhouse job into a `JobPosting`. A missing `id`, `title` or `absolute_url` → `FetchError` (via `required`). The date is read by the shared `parse_iso_time` (better no date than a wrong one). |
| `_location(posting)` | The job's location name, or `""`. Never crashes, even if `location` is missing or `null`. |

### Translation table (Greenhouse → JobPosting)

| Greenhouse field | JobPosting field |
|---|---|
| `id` (a number → turned into text) | `external_id` |
| `title` | `title` |
| `location.name` | `location` |
| `absolute_url` | `url` |
| `first_published` (converted to UTC) | `posted_at` |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **dict** `jobs` (ID → job) | `fetch()` | Same as Workday: no duplicates, O(1) insert. |
| **str** `external_id = str(posting["id"])` | `_to_job` | Greenhouse IDs are numbers, but our database column and `JobPosting` use text for IDs, because other sites have IDs like `JR0281401`. One type for all sites. |

### Special things to know
- **Official API vs. undocumented API:** Workday's JSON API is what its own web page uses (undocumented, so it can change without notice). Greenhouse's is **published for developers**, which makes it the most stable and clearly allowed source.
- **`datetime.fromisoformat`:** reads standard ISO dates, including the timezone (`-05:00`). `.astimezone(timezone.utc)` converts to UTC (data model D4).
- **`(posting.get("location") or {}).get("name", "")`:** safe access. If `location` is missing **or `null`**, use an empty dict, so the code never crashes on `None.get(...)`.
- **Board tokens must be verified:** the research found that the token `iai` belongs to a different company ("i.AI"). Confirm the board's company name before adding a company.

---

## 6c. `jobping/locations.py`

### General summary
Answers one question: **"is this location in Israel?"** It's needed for sites with
no Israel filter of their own (Greenhouse now; Intel's daily full scan later).
Companies write locations in many ways: `Tel Aviv`, `Herzliya`, `Israel - Raanana`,
`Rehovot,ISR`...

### Functions and constants

| Name | What it is / does |
|---|---|
| `ISRAEL_PLACES` | A list of Israeli place names and spellings (`israel`, `isr`, `tel aviv`, `herzliya`, `petach tikva`, ...) |
| `_PATTERN` | One compiled regex that finds any of them as a **whole word**, ignoring case. Built **once**, when the module loads. |
| `is_in_israel(location)` | `True` if the location contains an Israeli place. Handles `None` or empty text safely. |

### Data structures

| Structure | Why |
|---|---|
| **list** of place names | Easy to read and extend: add a city = add a word. |
| **compiled regex** | Checks all places in one pass, much faster than looping over 40 words for every job. |

### Special things to know
- **`IL` is deliberately not in the list:** `"Chicago, IL"` means Illinois! A test checks this.
- **Whole words (`\b`):** `lod` (the city Lod) must not match `Lodi, CA`. Another test checks this.
- **Same technique as `relevance.py`:** a list of words → one regex with word boundaries.

---

## 6d. `jobping/fetchers/eightfold.py`

### General summary
The adapter for companies on **Eightfold**: Amdocs today, and Microsoft and Qualcomm
are ready in the config (`enabled: false`) because they currently block automated
clients. It asks the site for jobs with `location=Israel`, reads all pages
(10 per page), **double-checks** each job is really in Israel, and converts it to a
`JobPosting`, with a **real posting date**.

### Functions

| Function | What it does |
|---|---|
| `__init__(company, client, *, host, domain, location, sleep)` | `host` = the careers site (`jobs.amdocs.com`). `domain` = which company's board (Eightfold hosts many companies). `location` defaults to `"Israel"`. |
| `fetch()` | Page loop with `start` = 0, 10, 20... until a page is empty or `count` is reached. Keeps only Israeli positions. Stores by ID (no duplicates). Safety stop at 2,000. |
| `_fetch_page(start)` | One request. Checks the **`status` inside the JSON body** is 200 (Eightfold can say "error" inside an HTTP 200 answer), and that `data.positions` is a list. Otherwise **fail loudly**. |
| `_to_job(position)` | Translates one position. ID: `atsJobId` (the company's own ID), else `displayJobId`, else Eightfold's `id`. |
| `_in_israel(position)` | `True` if `standardizedLocations` has the country code `IL` (e.g. `"Ra'anana, Center District, IL"` or just `"IL"`), or a location text names an Israeli place. |

### Translation table (Eightfold → JobPosting)

| Eightfold field | JobPosting field |
|---|---|
| `atsJobId` → `displayJobId` → `id` | `external_id` |
| `name` | `title` |
| `locations` (joined with `; `) | `location` |
| `https://{host}` + `positionUrl` | `url` |
| `postedTs` (Unix seconds) | `posted_at` (UTC) |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **dict** `jobs` (ID → job) | `fetch()` | No duplicates, as in the other adapters. |
| **dict** `params` | `_fetch_page` | The URL query (`?domain=...&location=...&start=...`). httpx builds and encodes the URL from it, safely. |

### Special things to know
- **Errors inside a "successful" answer:** HTTP says 200, but the body can say `"status": 403`. Checking only the HTTP code would miss it. Lesson: **validate the content, not just the envelope**.
- **Defense in depth:** the site already filters by `location=Israel` (a free-text search), and we check again with the country code. Two independent checks are safer than one.
- **`a or b or c`:** returns the **first** value that isn't empty/`None`, a short way to write fallbacks.
- **Unix timestamp:** seconds since 1 Jan 1970 UTC. `datetime.fromtimestamp(ts, timezone.utc)` converts it.
- **`enabled: false` in the config:** a company can be listed (with all its settings ready) without being checked. Microsoft and Qualcomm answer `429` to any automated client, so they stay off until that changes, and they don't trigger a "site broken" email every few runs.

---

## 6e. `jobping/fetchers/lever.py`

### General summary
The adapter for companies on **Lever** (Mobileye today). It uses Lever's **official
public postings API**. One request returns **all** of a company's jobs as a JSON
**list**. Lever runs two separate regions (**global** and **EU**), and Mobileye is on
the EU one. Each job has a **country code**, so filtering to Israel is exact.

**How Mobileye was found:** Mobileye's careers site looks custom, but its HTML
contains links to `jobs.eu.lever.co/mobileye/...`, so it's a front for Lever. The
job ID in the user's link (a UUID) matched a Lever posting ID.

### Functions and constants

| Name | What it is / does |
|---|---|
| `API_HOSTS` | `{"global": "api.lever.co", "eu": "api.eu.lever.co"}`: region → API address |
| `__init__(company, client, *, site, region, sleep)` | Picks the API address for the region (an unknown region → `ValueError`: fail fast) and builds the URL for the company's `site` name. |
| `fetch()` | One GET request with `mode=json`. Checks the answer is a **list** (otherwise fail loudly). Keeps Israeli jobs. Stores by ID. |
| `_to_job(posting)` | Translates one posting. A missing `id`, `text` or `hostedUrl` → `FetchError`. |
| `_in_israel(posting)` | `True` if `country == "IL"`, **or** the main location or any of `allLocations` is an Israeli place (a job listed in Munich **and** Petah Tikva counts). |

### Translation table (Lever → JobPosting)

| Lever field | JobPosting field |
|---|---|
| `id` (a UUID, e.g. `d85072cf-3d47-...`) | `external_id` |
| `text` | `title` |
| `categories.location` | `location` |
| `hostedUrl` | `url` |
| `createdAt` (**milliseconds** since 1970) | `posted_at` (÷ 1000, UTC) |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **dict** `API_HOSTS` (region → host) | module constant | A lookup table: adding a region = one line, with no `if region == ...` chains. |
| **dict** `jobs` (ID → job) | `fetch()` | No duplicates, as in every adapter. |
| **list** `places` | `_in_israel` | The main location + all extra locations, checked in one `any(...)`. |

### Special things to know
- **UUID:** a 128-bit ID written as 36 characters (`d85072cf-3d47-4c42-...`). It's practically guaranteed to be unique without a central counter. Lever uses them as job IDs.
- **Milliseconds vs. seconds:** Lever's `createdAt` is in **milliseconds**, while Eightfold's `postedTs` is in **seconds**. Mixing them up would give dates in the year 58,000! Hence `/ 1000`, and a test checks the exact time.
- **Data residency (EU region):** some companies keep their data on European servers for privacy laws (like GDPR), so the same platform has two addresses.
- **`any(...)`:** `True` if at least one item is true. It stops at the first match.

---

## 6f. `jobping/fetchers/ashby.py`

### General summary
The adapter for companies on **Ashby** (Monday.com today). It uses Ashby's **official
public job-board API**. One request returns **all** jobs. Each job has a **postal
address with a country** (`"Israel"`), which makes filtering exact, plus location
names as a fallback. Jobs the company hid (`isListed: false`) are skipped.

**How Monday.com was found:** its careers page links to `jobs.ashbyhq.com/monday.com`.

### Functions

| Function | What it does |
|---|---|
| `__init__(company, client, *, board, sleep)` | Builds the API address from the board name (e.g. `monday.com`). |
| `fetch()` | One GET request. Checks the answer has a `jobs` list (otherwise fail loudly). Keeps **listed** Israeli jobs, then `convert_all`. |
| `_to_job(job)` | Translates one Ashby job. Requires `id`, `title`, `jobUrl`. Date from `publishedAt` via `parse_iso_time`. |
| `_in_israel(job)` | `True` if the postal address country is Israel, or the main or any secondary location is an Israeli place. |

### Translation table (Ashby → JobPosting)

| Ashby field | JobPosting field |
|---|---|
| `id` (a UUID) | `external_id` |
| `title` | `title` |
| `location` | `location` |
| `jobUrl` | `url` |
| `publishedAt` (ISO, converted to UTC) | `posted_at` |

### Special things to know
- **The 5th adapter looks almost the same as the 2nd (Greenhouse).** That's the point of the shared base class: each adapter only describes what is *different* about its platform (address, field names, how to find Israel). Paging, retries, skipping bad records and duplicates are shared.
- **Nested optional data:** `(job.get("address") or {}).get("postalAddress") or {}` walks two levels down safely, even if a level is missing or `null`.

---

## 6g. `jobping/fetchers/comeet.py`

### General summary
The adapter for companies on **Comeet**, an Israeli hiring platform that is the most
common one among **Israeli startups** (Fiverr, SolarEdge, VAST Data, DriveNets,
Claroty, AI21...: 25 companies). It uses Comeet's documented **Careers API**, which
companies use to show jobs on their own career sites. Each company needs two settings:
its Comeet **company ID** (e.g. `"60.002"`) and its **public token**.

**How companies were found:** Comeet job links look like
`comeet.com/jobs/<name>/<company ID>/<job>/<job ID>`, so a **web search** for Comeet
links gives the company ID. The company's public Comeet page contains the token
(the page itself uses it to load jobs). A script then confirmed each company's name
and counted its Israel jobs through the API.

### Functions

| Function | What it does |
|---|---|
| `__init__(company, client, *, company_uid, token, sleep)` | Builds the API URL. Refuses an ID or token that isn't **text** (`ValueError` → `MisconfiguredFetcher`), see the YAML trap below. |
| `fetch()` | One GET request with the token. The answer must be a **list** (otherwise fail loudly). Keeps public (`is_internal` false) Israeli positions, then `convert_all`. |
| `_to_job(position)` | Requires `uid` and `name`. Link: the company's own job page (`url_active_page`), else Comeet's hosted page. |
| `_in_israel(position)` | `location.country == "IL"`, or the location's name or city is an Israeli place. |

### Translation table (Comeet → JobPosting)

| Comeet field | JobPosting field |
|---|---|
| `uid` (e.g. `"37.47B"`) | `external_id` |
| `name` | `title` |
| `location.name` | `location` |
| `url_active_page` → `url_comeet_hosted_page` → `position_url` | `url` |
| *(none: `time_updated` is the last edit, not the posting date)* | `posted_at = None` |

### Special things to know
- **The YAML trap:** in YAML, `company_uid: 19.000` (no quotes) is read as the **number** `19.0`, which would quietly become the wrong ID. Zenity's real ID is `19.000`! So IDs are always quoted in the config, the adapter rejects non-text IDs, and a test checks this. Lesson: **config formats guess types**, so validate what you read.
- **A "public" token:** it's not a secret. It's embedded in the company's own public page so that page can load its jobs, so it can live in the config file. (Our real secret, the Gmail App Password, stays in `.env`.)
- **Don't invent data:** Comeet has `time_updated`, not a posting date. Using it as `posted_at` would be wrong, so we store `None` (the same choice as Workday).
- **A wrong token** gets HTTP 400 → `FetchError` right away (400 means "your request is wrong", so retrying won't help).

---

## 6h. `jobping/fetchers/apple.py`

### General summary
The first adapter for a **company's own careers system** (one adapter, one company).
Apple has **no public jobs API**, but its search page `jobs.apple.com/en-il/search?location=israel-ISR`
**embeds the results as JSON** inside a `<script>` tag. The adapter reads that data page
by page (20 jobs per page, `&page=1, 2, ...`), with a 2-second pause before each page.

**Why Apple but not Google?** Google's careers page embeds its jobs too, but Google's
`robots.txt` explicitly says `Disallow: /about/careers/applications/jobs/results`. JobPing
respects what sites ask (ADR-001), so Google isn't watched.

### Functions and constants

| Name | What it is / does |
|---|---|
| `EMBEDDED_DATA` | A regex that finds `window.__staticRouterHydrationData = JSON.parse("...")` in the page |
| `fetch()` | Loops over pages until it has `totalRecords` postings or a page is empty (a `for ... else` raises if 100 pages weren't enough). Double-checks Israel, then `convert_all`. |
| `_fetch_page(page)` | Gets one page, finds the embedded data, decodes it **twice** (see below), and checks `loaderData.search.searchResults` is a list. Otherwise **fail loudly**: "page no longer contains job data (site changed?)". |
| `_to_job(posting)` | Requires `positionId`, `postingTitle`, `transformedPostingTitle`. Link: `jobs.apple.com/en-il/details/<id>/<slug>`. Date: `postDateInGMT` (a real posting time). |
| `_in_israel(posting)` | Any location with `countryID == "iso-country-ISR"` or `countryName == "Israel"`. |

### Data structures

| Structure | Why |
|---|---|
| **dict** (ID → job) inside `convert_all` | Apple lists the **same job more than once** (134 entries, 100 real jobs on 2026-11-18, e.g. `200695651-0865` and `-0836`). Keying by `positionId` keeps each real job once, so there are no duplicate emails. |

### Special things to know
- **Decoding twice:** the page contains `JSON.parse("{\"loaderData\": ...}")`, which is JSON **inside a string**. `json.loads` #1 turns the JavaScript string literal into text, and `json.loads` #2 turns that text into Python data.
- **`for ... else`:** the `else` block runs only if the loop finished **without** `break`. Here that means "we read 100 pages and never reached the total", which is a safety stop.
- **Fragility (an honest trade-off):** embedded page data isn't an official API, so a redesign can break it. The checks make that visible right away (a PROBLEM email) instead of silently returning 0 jobs.
- **Slow pages:** each page is ~260 KB of HTML, and a full Apple check takes ~1.5 minutes. That's fine for a 20-minute schedule.
- **Testing without Apple:** the tests build fake HTML pages exactly the way Apple does, `JSON.parse(json.dumps(json.dumps(data)))`, so they cover the double decoding.

---

## 6i. `jobping/fetchers/amazon.py`

### General summary
Amazon's own careers site, `amazon.jobs`. Its search page gets its results from a JSON
address that anyone can call: `www.amazon.jobs/en/search.json`. JobPing asks it for
Israel only (`normalized_country_code[]=ISR`), newest first, **100 jobs per request**
(`offset=0, 100, ...`), with a 2-second pause between requests. Amazon's `robots.txt`
allows this (it only disallows `/internal` pages).

### Functions and constants

| Name | What it is / does |
|---|---|
| `PAGE_SIZE = 100` | The most jobs Amazon returns per request, so ~156 Israeli jobs = 2 requests |
| `fetch()` | Asks page after page (`offset` = how many we already have) until we have `hits` jobs or a page is empty. Double-checks `country_code == "ISR"`, then `convert_all`. |
| `_fetch_page(offset)` | One request. **Fails loudly** if the answer isn't JSON, has no `jobs` list, or has a non-empty `error` field. |
| `_to_job(posting)` | Requires `id_icims` (Amazon's job number, e.g. `10612746`), `title`, `job_path`. Link: `www.amazon.jobs` + `job_path`. Location: `city`. |
| `_parse_date(text)` | `"December  3, 2026"` → midnight UTC that day. Unreadable → `None` (the date is optional). |

### Translation table (Amazon → JobPosting)

| Amazon field | JobPosting field |
|---|---|
| `id_icims` | `external_id` |
| `title` | `title` |
| `city` (or `location`) | `location` |
| `"https://www.amazon.jobs" + job_path` | `url` |
| `posted_date` (a day, no time) | `posted_at` |

### Special things to know
- **Two spaces in the date:** Amazon writes `"December  3, 2026"` (two spaces before a one-digit day). `" ".join(text.split())` turns any run of spaces into one space before parsing.
- **`strptime("%B %d, %Y")`:** "string parse time". `%B` = full month name, `%d` = day, `%Y` = 4-digit year. It's the opposite of `strftime` (formatting).
- **A date without a time:** Amazon gives only the day, so we store midnight UTC. Our model requires a timezone, so `.replace(tzinfo=timezone.utc)` adds one.
- **`"normalized_country_code[]"`:** the `[]` in the name is how this site receives a *list* parameter. It's part of the name, and httpx encodes it as `%5B%5D`.

---

## 6j. `jobping/fetchers/phenom.py`

### General summary
**Phenom** is a hiring platform used by large companies. Cisco's site
`careers.cisco.com` runs on it. Like Apple, there's no public API, but the search page
**embeds its results as JSON**: `phApp.ddo = {...}`. JobPing asks for
`/global/en/search-results?qcountry=Israel&from=0, 10, 20...` (10 jobs per page),
with a 2-second pause before each page.

It's named after the **platform**, not after Cisco, so another company on Phenom can be
added with config only (`platform: phenom`, `host: ...`).

### Functions and constants

| Name | What it is / does |
|---|---|
| `EMBEDDED_DATA` | A regex that finds `phApp.ddo = {...};` up to the next `phApp.` statement |
| `fetch()` | Reads pages until it has `totalHits` jobs or a page is empty (a `for ... else` raises after 100 pages). Double-checks Israel, then `convert_all`. |
| `_fetch_page(start)` | One page. Finds the embedded data, decodes it **once**, reads `eagerLoadRefineSearch.data.jobs`. Otherwise **fails loudly**. |
| `_in_country(posting)` | Keeps a job if its main `country` is Israel, **or** any place in its `multi_location` list is in Israel (`is_in_israel`). |
| `_to_job(posting)` | Requires `jobId`, `title`. Link: `careers.cisco.com/global/en/job/<jobId>`. Date: `postedDate`. Location: the job's **Israeli** places. |

### Special things to know
- **Multi-location jobs (a real case):** one Cisco job is listed as "Zurich, Switzerland" but is also open in Tel Aviv. Checking only `country` would lose it, and showing only `location` would say "Zurich" in your email. So both the filter and the location look at **all** its places.
- **The `s=1` trap:** the site's own "next page" link adds `&s=1`, and that **drops the Israel filter** (49 jobs → 1,382 worldwide). Found while testing; there's a test for it.
- **Decoded once, not twice:** Apple's data is JSON *inside a string*, while Phenom's is a plain JavaScript object, which is already valid JSON.
- **Non-greedy regex `.*?`:** stops at the **first** `}; phApp.`, not the last one in the page.

---

## 7. `jobping/fetchers/registry.py`

### General summary
Reads `config/companies.yaml` and creates the right fetcher for each company:
**"config per company"** (ADR-001 §3.1). Adding a company on a supported platform
needs no code (NFR-5).

### Functions

| Function | What it does |
|---|---|
| `company_names(path)` | Returns `{key: display name}`, e.g. `{"nvidia": "NVIDIA"}`, for email subjects. Built with a **dict comprehension**. |
| `load_fetchers(path, client)` | Reads the YAML. For each company: takes out `key`, `platform`, `name` and `enabled` (skips the company if `enabled: false`), finds the class for the platform in `PLATFORMS`, and creates the fetcher with the remaining settings. A **bad entry** (unknown platform, missing or wrong setting) becomes a `MisconfiguredFetcher` for that company only. |
| `MisconfiguredFetcher` | A stand-in for a company with a bad config entry. Its `fetch()` always raises `FetchError("bad entry in companies.yaml: ...")`, so the problem is **recorded like a broken site** (a failed run, then a "PROBLEM" email after 3) while **all other companies keep running** (NFR-4). |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **dict** `PLATFORMS` (name → class) | `{"workday": ..., "greenhouse": ..., "eightfold": ..., "lever": ..., "ashby": ..., "comeet": ..., "phenom": ..., "apple": ..., "amazon": ...}` | A **lookup table**: choose the class by name in O(1), with no long `if/elif` chain. A new platform = one new line. |
| **dict** copy `settings = dict(entry)` | inside the loop | `.pop()` removes keys, so we work on a **copy** and never change the original config data. |
| **list** `fetchers` | the result | One fetcher per company, in config order. |

### Special things to know
- **Classes are values in Python:** `WorkdayFetcher` (without `()`) is the class itself, stored in a dict and called later to create an object.
- **`**settings`:** unpacks a dict into named arguments: `{"host": "x"}` becomes `host="x"`. One line can create any fetcher, whatever its settings.
- **`dict.pop(key)`:** removes a key and returns its value. `pop("name", None)` returns `None` instead of an error when the key is missing.
- **`type[Fetcher]`:** a type hint meaning "a class that is Fetcher or a child of it."
- **Why not just crash on a bad entry? (a real bug, 2026-11-18):** the first version raised `ValueError` for an unknown platform. A scheduled run that had loaded the code *before* the Lever adapter existed then read a config that already mentioned Lever, and **the whole run crashed for all 17 companies**. Lesson: in a long-running service, one bad item should fail **alone**, visibly, and not take everything down. This is the **null object / placeholder** idea: an object that fits the normal interface but represents "something is wrong here."
- **`except (TypeError, ValueError)`:** a missing required setting (e.g. no `host`) raises `TypeError` when the class is created; a bad value (e.g. an unknown Lever region) raises `ValueError`.

---

## 8. `jobping/schema.sql`

### General summary
The SQL that **creates the database tables**: `jobs`, `alerts` and `runs`, exactly as
designed in `docs/data-model.md`. It always holds the **latest** schema (now version 2)
and runs **once**, when the database file is new. Existing databases are upgraded by
**migrations** instead (see below).

### `jobping/migrations/` — upgrading existing databases
| File | What it does |
|---|---|
| `002_recovered_alert_kind.sql` | Version 1 → 2: allows the alert kind `recovered`. SQLite can't change a `CHECK` rule in place, so it uses the standard **table rebuild**: create `alerts_new` with the new rule → copy all rows → drop `alerts` → rename → recreate the indexes. |

**The rule for future schema changes:** update `schema.sql` (for new databases) **and**
add `migrations/00N_<name>.sql` (for existing ones), then increase `SCHEMA_VERSION`.
A test builds a real version-1 database (from `tests/fixtures/schema_v1.sql`) and
checks the upgrade keeps the data.

### What each part does

| Part | What it does |
|---|---|
| `CREATE TABLE jobs` | Every job ever seen. `UNIQUE (company, external_id)` lets the **database itself** guarantee one row per real job. |
| `CREATE TABLE alerts` | Every email to send. `status` is `pending` → `sent` or `failed`. |
| `CREATE TABLE runs` | One row per fetch attempt. Used for "first run?" (FR-7) and "site broken?" (FR-8). |
| `CREATE UNIQUE INDEX alerts_one_per_job ... WHERE kind = 'job'` | At most **one job alert per job**. |
| `CREATE INDEX alerts_by_status`, `runs_by_company_time` | Make the common searches fast. |

### Special things to know
- **`INTEGER PRIMARY KEY`:** SQLite numbers the rows automatically (1, 2, 3...).
- **`NOT NULL`:** the column must always have a value.
- **`CHECK (...)`:** a rule the database enforces on every row, e.g. `status IN ('pending', 'sent', 'failed')`. A typo like `'sentt'` is rejected.
- **`REFERENCES jobs (id)`:** a **foreign key**: an alert can only point at a job that really exists.
- **`UNIQUE`:** no two rows may have the same values in these columns.
- **Index:** like the index at the back of a book. The database finds rows without reading the whole table.
- **Partial index (`WHERE kind = 'job'`):** the uniqueness rule applies **only** to job alerts. Summary and health alerts have no job, so they must not be limited.
- **Why rules in the database and not only in Python?** The database is the last line of defense: even if our code has a bug, it can't store a duplicate or a broken link.
- **Times as text** (`'2026-11-18T09:15:00Z'`): SQLite has no real date type, and this ISO format sorts correctly as text.

---

## 9. `jobping/repository.py`

### General summary
The **only** file that talks to the database (ADR-002). Every other part of
JobPing calls its methods (`save_job`, `pending_alerts`, ...) and never writes SQL.
If we ever switch to PostgreSQL, only this file and `schema.sql` change.

### Constants and helper functions

| Name | What it is / does |
|---|---|
| `SCHEMA_VERSION = 2` | The schema version this code expects. |
| `MIGRATIONS_DIR` | The `migrations/` folder with one upgrade file per version (`002_...sql`). |
| `MAX_SEND_ATTEMPTS = 5` | After 5 failed sends, an alert is marked `failed` and no longer retried. |
| `utc_now()` | The current time in UTC (the default clock). |
| `_to_text(datetime)` | datetime → `'2026-11-18T09:15:00Z'`, the format stored in the database. |
| `_from_text(text)` | `'2026-11-18T09:15:00Z'` → datetime with the UTC timezone. |

### Methods of `Repository`

| Method | What it does |
|---|---|
| `__init__(path, clock)` | Opens the database file (creating its folder if needed). `":memory:"` = a temporary database in memory (used in tests). Turns **foreign keys on** and creates the tables if the database is new. |
| `close()`, `__enter__`, `__exit__` | Close the database. The last two allow `with Repository(...) as repo:`, which closes automatically. |
| `_create_or_check_schema()` | Reads the version stored in the database (`PRAGMA user_version`). **0** = new → run `schema.sql`. **Older** → run each migration in order (1→2→...), keeping all data. **Newer** than the code → stop with an error. |
| `_run_script(file, version)` | Runs one SQL file **and** sets the new version number, in **one transaction**: all or nothing, so a crash can't leave a half-upgraded database. |
| `last_status_alert(company)` | The newest `health` or `recovered` alert kind for a company. `'health'` means a problem was reported and hasn't been resolved yet. |
| `start_run(company, kind)` | Records "a fetch started" (`status='running'`). Returns the run's ID. |
| `finish_run(run_id, jobs_fetched, new_jobs)` | Marks the run `ok`, with its counts. |
| `fail_run(run_id, error)` | Marks the run `failed`, with the error message. |
| `has_successful_run(company)` | Has this company ever had an `ok` run? If not, this is the **first run**, so send one summary email (FR-7). |
| `recent_runs(company, kind, limit)` | The latest runs, newest first. Used for "3 failures in a row?" (FR-8). |
| `save_job(job, is_relevant, create_alert)` | **The most important method.** New job → insert it (+ a pending alert if asked), **in one transaction**, and return `True`. Already-seen job → update only `last_seen_at` and return `False`. |
| `relevant_jobs(company)` | All relevant jobs of a company (for the summary email). |
| `_row_to_job(row)` | Converts a database row into a `JobPosting`. |
| `add_alert(kind, company)` | Creates a `summary` or `health` alert. |
| `pending_alerts()` | All alerts not sent yet, **including leftovers from earlier runs**, each with its job attached. |
| `mark_alert_sent(alert_id)` | `status='sent'` + `sent_at`. |
| `mark_alert_failed(alert_id, error)` | `attempts + 1`. Stays `pending` (retried next run) until `MAX_SEND_ATTEMPTS`, then `failed`. |

### How `save_job` knows a job is new
```sql
INSERT INTO jobs (...) VALUES (...)
ON CONFLICT (company, external_id) DO NOTHING
```
"Insert the job, but if a job with the same company + ID already exists, do nothing."
Then `cursor.rowcount` says how many rows were inserted: **1 = new, 0 = seen before.**
The **database** decides, using its `UNIQUE` rule, in a single step. It's also faster
and safer than first asking "does it exist?" and then inserting.

### Data structures

| Structure | Where | Why |
|---|---|---|
| **SQLite tables** | the whole database | Fixed, well-defined columns with rules (unique, foreign key, check), which is exactly our data (ADR-002). |
| **`sqlite3.Row`** | every query result | Read columns by name (`row["title"]`) rather than by position (`row[2]`). Clearer, and doesn't break if columns are reordered. |
| **tuple** `(job.company, job.external_id, ...)` | values for `?` placeholders | A fixed, ordered group of values that matches the order of the `?` marks. |
| **list** of `JobPosting` / `Alert` / `Run` | return values | Clean Python objects for the rest of the code. |

### Special things to know
- **`?` placeholders:** values are never pasted into SQL text. `sqlite3` passes them separately, which **prevents SQL injection** (a classic security bug and a common interview question).
- **Transactions with `with self._conn:`** everything inside is saved **together** (commit) or, if an error happens, **undone together** (rollback). In `save_job` this guarantees a new job and its alert can't be separated by a crash: the at-least-once delivery from the data model.
- **`PRAGMA foreign_keys = ON`:** SQLite **ignores** foreign keys unless you switch them on for every connection. It's an easy trap to fall into.
- **`PRAGMA user_version`:** a number SQLite keeps inside the database file. We use it as the **schema version** (ADR-002, Q-B).
- **Injected clock (`clock` parameter):** the repository asks `self._clock()` for the time instead of the real clock, so tests use a fake clock and can check exact times. This is dependency injection again, like `sleep` in the fetchers.
- **`LEFT JOIN`** (in `pending_alerts`): "give me every alert, plus its job **if it has one**." Summary and health alerts have no job, so a plain `JOIN` would lose them.
- **`CASE WHEN ... THEN ... ELSE ... END`** (in `mark_alert_failed`): an if/else inside SQL. It decides `pending` or `failed` in the same update.
- **`@staticmethod`:** a method that uses neither `self` nor `cls`. It's just a helper that lives in the class.
- **`__enter__` / `__exit__`:** what makes a class work with `with`. These are called a *context manager*.
- **`yield` in a pytest fixture:** the test runs at the `yield`; the code after it (closing the database) runs when the test finishes.

---

## 10. `jobping/messages.py`

### General summary
Writes the **text** (subject + body) of the three kinds of email: a new job, the
first-run summary, and "a site is broken." It only builds text and never sends:
sending is `notifier.py`'s job. Keeping them apart means the text can be tested
without any email, and a future WhatsApp notifier can reuse the same text.

### Functions

| Function | What it does |
|---|---|
| `job_message(job, company_name)` | One new job (FR-5). Subject: `[JobPing] NVIDIA: Software Student (Yokneam)`. Body: title, location, posting time (if known, in Israel time), link. |
| `summary_message(company_name, jobs)` | First run for a company (FR-7): "now watching, N relevant jobs open," with each job and its link. Also sent when N = 0, as confirmation that watching started. |
| `combined_summary_message(companies)` | **Several** companies had their first run together (e.g. a batch of 28 added at once): **one** email listing companies with relevant jobs first (with links), then one line naming the companies with none. Asked for by the user, so the inbox isn't flooded. |
| `health_message(company_name, runs)` | A site seems broken (FR-8): the recent checks with time, status and error. |
| `recovered_message(company_name, latest)` | The company works again after a PROBLEM email: "Good news...", the latest check's time and job count. |
| `_city(location)` | `"Israel, Haifa"` → `"Haifa"` for the subject. Anything else (e.g. `"2 Locations"`) stays as it is. |
| `_one_line(text)` | Collapses extra spaces and line breaks. A line break inside an email subject is not allowed. |
| `_israel_time(moment)` | UTC → Israel time, as text like `18 Nov 2026, 11:15` (data model D4: store UTC, show local). |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **frozen dataclass** `Message(subject, body)` | the return value of every function | Gives the two parts **names** (`message.subject`) instead of a tuple (`message[0]`), which is clearer and harder to mix up. Frozen, so a message can't be changed on its way to sending. |
| **list of lines** `lines = [...]` then `"\n".join(lines)` | building the body | Adding lines to a list and joining once is cleaner (and faster) than adding strings together again and again. |

### Special things to know
- **`ZoneInfo("Asia/Jerusalem")`:** knows Israel's rules, including summer/winter time, so the conversion is always right. On Windows it needs the `tzdata` library.
- **`str.removeprefix("Israel, ")`:** removes the text only if the string starts with it.
- **Separation of concerns:** *what to say* (messages) is separate from *how to send it* (notifier).

---

## 11. `jobping/notifier.py`

### General summary
**Sends** messages (ADR-003). `Notifier` is the template; `EmailNotifier` sends
through Gmail, using a separate JobPing account with an App Password read from
the `.env` file. It's the same idea as the fetchers: a WhatsApp or Telegram
notifier could be added later as another class, with nothing else changing.

### Constants

| Name | Value | Meaning |
|---|---|---|
| `GMAIL_HOST` / `GMAIL_PORT` | `smtp.gmail.com` / `587` | Gmail's sending server, on the port for STARTTLS |
| `TIMEOUT_SECONDS` | 30 | Give up if Gmail doesn't answer |
| `REQUIRED_SETTINGS` | `SMTP_USER`, `SMTP_APP_PASSWORD`, `ALERT_TO` | Must all be in `.env` |

### Classes and functions

| Name | What it does |
|---|---|
| `NotifyError` | Our error type for "the message could not be sent." Main (step 6) catches it, and the alert stays pending for a retry. |
| `Notifier` | Abstract template: every notifier must have `send(message)`. |
| `EmailNotifier.__init__(user, app_password, to, ...)` | Stores the settings. `smtp_class` can be replaced by a fake in tests. |
| `EmailNotifier.from_env(env_file)` | **Factory method:** reads the three settings from `.env`, lists any that are missing in one clear error, and removes the spaces Google shows inside App Passwords. |
| `EmailNotifier.send(message)` | Builds a plain-text email, connects to Gmail, **encrypts the connection (STARTTLS)**, logs in and sends. Any problem → `NotifyError`. |
| `if __name__ == "__main__":` | Lets you send a **test email** by running `.venv\Scripts\python.exe -m jobping.notifier`. |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **`EmailMessage`** (Python's built-in email object) | `send()` | Handles email formatting rules for us (headers, encoding of Hebrew, line endings). Writing raw email text by hand is error-prone. |
| **tuple** `REQUIRED_SETTINGS` | constant | A fixed list that never changes, so a tuple (immutable) rather than a list. |
| **list** `missing` | `from_env()` | Collects *all* missing settings, so the error lists them all at once, not one per try. |

### Special things to know
- **SMTP:** the standard protocol for *sending* email. Python has it built in (`smtplib`).
- **STARTTLS:** connect normally, then **upgrade to an encrypted** connection *before* logging in, so the password is never sent in plain text. A test checks this order.
- **Environment variables + `.env`:** secrets live outside the code. `load_dotenv` copies `.env` into `os.environ`. `.env` is in `.gitignore` (NFR-6).
- **`except (smtplib.SMTPException, OSError)`:** catches two kinds of error in one line. `OSError` covers network problems (no internet, timeout).
- **`if __name__ == "__main__":`** this code runs only when the file is **run directly**, not when another file imports it.
- **Fake SMTP server in tests:** `smtp_class=FakeSMTP` records every step. No real email is sent, and the tests run offline. This is dependency injection again.

---

## 12. `jobping/main.py` + `__main__.py`

### General summary
**One complete JobPing run**: for each company fetch → filter → save → create
alerts; check whether any site looks broken; send all pending emails; write a log;
exit. Task Scheduler starts it every 20 minutes ("run once, then exit", ADR-004).
This is the only file that connects all the other parts.

`__main__.py` (two lines) makes `python -m jobping` start `main()`.

### Constants

| Name | Value | Meaning |
|---|---|---|
| `ROOT`, `DB_PATH`, `LOG_PATH`, ... | paths | All built from the project folder, so the program works from any starting folder (Task Scheduler starts it elsewhere) |
| `MAX_JITTER_SECONDS` | 120 | Random start delay of 0–2 minutes, so requests don't hit sites at exact times (ADR-001) |
| `FAILURES_BEFORE_HEALTH_ALERT` | 3 | 3 failed runs in a row → "site broken" email (FR-8) |
| `MIN_JOBS_FOR_DROP_CHECK` | 5 | "Suddenly 0 jobs" only counts if the site had at least 5 before |

### Functions

| Function | What it does |
|---|---|
| `run_once(fetchers, rules, repo, notifier, names)` | **The heart of JobPing.** Checks every company, adds health alerts where needed, sends pending emails, returns a `RunReport`. Receives all its parts as parameters, so tests can pass fakes. |
| `check_company(fetcher, rules, repo, report)` | One company: is this its first run? → record run start → fetch → if it fails, record the failure and **return without raising** (NFR-4) → save every job (alert only if new, relevant and not first run) → on the first run, add one summary alert → record run finished. |
| `needs_health_alert(repo, company)` | **Rule 1:** the last 3 runs failed and the one before didn't → `True`. **Rule 2:** the site suddenly returned 0 jobs after ≥ 5 → `True`. True only when a problem **starts**, so you get one email per problem, not one every 20 minutes. |
| `needs_recovery_alert(repo, company)` | `True` when the latest run succeeded **with jobs**, and the company's newest status alert is `health`. So every PROBLEM email is followed by **exactly one** RECOVERED email, and there's none without a problem first. |
| `send_pending_alerts(repo, notifier, names, report)` | Sends every pending alert (including leftovers from earlier runs). If **more than one first-run summary** is pending, they become **one combined email**. Each email remembers which alerts it covers: success → all of them `sent`, failure → all of them `mark_alert_failed` (retried next run together). |
| `build_message(alert, company_name, repo)` | Chooses the right email text by alert kind: job / summary / health. |
| `main(argv)` | Program entry point: reads the `--no-jitter` option, sets up logging, waits a random delay, builds the real parts (config, Gmail, database, HTTP client), calls `run_once`, logs a summary line. Returns an **exit code**: 0 = all good, 1 = something failed, 2 = crashed. |
| `setup_logging()` | Log to `logs/jobping.log` (and to the screen when there is one). |

### The order inside `check_company` matters
`has_successful_run` is asked **before** this run is recorded. Otherwise the current
run would count itself, and the first run would never be detected.

### Data structures

| Structure | Where | Why |
|---|---|---|
| **dataclass** `RunReport` (not frozen) | counts during a run | Named counters that are **updated** as the run goes on (so not frozen). The `ok` property gives a yes/no answer for the exit code. |
| **dict** `names` (key → display name) | email subjects | Look up "nvidia" → "NVIDIA" in O(1). `names.get(key, key)` falls back to the key if a company was removed from config. |
| **list** of `Run` (newest first) | `needs_health_alert` | Slicing (`runs[:3]`) gives "the latest 3" directly. |
| **list of (Message, list[Alert]) pairs** | `send_pending_alerts` | Separates *what we send* (emails) from *what we record* (alerts). One email can cover many alerts (the combined summary), and the pair keeps them together, so the database is updated correctly whether sending succeeds or fails. |

### Special things to know
- **"Run once, then exit":** no endless loop inside the program. If a run crashes, the next one starts fresh 20 minutes later.
- **`except Exception` per company:** catches *any* error from one adapter (even a bug), records it, and moves on to the next company. This is how NFR-4 becomes real.
- **`match alert.kind: case "job": ...`** is Python's `match` statement (structural pattern matching), a clean alternative to a long `if/elif` chain. `case _:` means "anything else."
- **`next((r for r in runs if ...), None)`:** finds the **first** item that matches, or `None` if there's none. The part in parentheses is a *generator expression*.
- **`new_relevant += relevant`:** in Python `True` counts as 1 and `False` as 0, so this adds 1 only for relevant jobs.
- **Logging (`logging` module):** each line gets a time and a level (INFO / WARNING / ERROR). `log.exception(...)` also writes the full error trace. Better than `print`, because it goes to a file you can read later.
- **`RotatingFileHandler`:** when the log reaches 1 MB, it starts a new file and keeps only the last 4. So **logs can never fill the disk**.
- **`argparse`:** reads command-line options like `--no-jitter` and creates `--help` automatically.
- **Exit codes:** a number a program returns when it ends. 0 means success; Task Scheduler shows it as "Last Run Result."
- **`raise SystemExit(main())`** (in `__main__.py`): ends the program with `main()`'s exit code.
- **`python -m jobping`:** `-m` runs a *package*; Python looks for `jobping/__main__.py`.
- **`@property`:** `report.ok` is read like a field but is calculated each time.

---

## 13. `scripts/install_task.ps1`

### General summary
A PowerShell script that registers JobPing in **Windows Task Scheduler** (ADR-004):
run `pythonw -m jobping` in the project folder, starting 1 minute after installing,
then every 20 minutes. Run it once; it doesn't need to run again.

### Settings it chooses, and why

| Setting | Why |
|---|---|
| `pythonw.exe` (not `python.exe`) | Runs **without** a black console window popping up every 20 minutes |
| `-WorkingDirectory` = project folder | So `python -m jobping` finds the `jobping` package |
| `-StartWhenAvailable` | A run missed while the PC slept or was off starts as soon as it wakes |
| `-MultipleInstances IgnoreNew` | Never two runs at the same time (they would compete for the database) |
| `-ExecutionTimeLimit 15 min` | Stops a run that hangs, so it can't block the next ones |
| `-AllowStartIfOnBatteries` | Also runs on a laptop that's not plugged in |

**Uninstall:** `Unregister-ScheduledTask -TaskName JobPing -Confirm:$false`

### `scripts/list_companies.py`
Generates **`docs/companies.md`**, the list of all watched companies (summary by platform,
then every company numbered, plus the disabled ones), **from `config/companies.yaml`**.
Because the list is generated rather than written by hand, it can't go out of date:
after changing the company list, run `.venv\Scripts\python.exe scripts/list_companies.py`.
It uses a `defaultdict(list)` to group companies by platform (a dict that creates an
empty list the first time a key is used), and sorts the biggest platform first.

---

## 14. Config files

| File | What it holds | Notes |
|---|---|---|
| `config/relevance.yaml` | The three keyword lists: `level`, `field`, `exclude` | Edit to change what counts as relevant. No code change. |
| `config/companies.yaml` | The companies to watch: `key`, `name`, `platform` + platform settings | `key` is stored in the database, so **never change it**. The Workday `facets` are the location filters: usually one Israel country ID (shared by all Workday companies, only the filter name differs), or a list of office IDs when a company has no country filter (Intel, Palo Alto). |

**Why YAML?** It's easy for humans to read and edit, it supports comments, and it maps directly to Python lists and dicts.

| `.env` (never uploaded) | Your real secrets: `SMTP_USER`, `SMTP_APP_PASSWORD`, `ALERT_TO` | Copy of `.env.example` with real values. In `.gitignore`. |

---

## 15. Tests

Run all tests: `.venv\Scripts\python.exe -m pytest -v`

| File | What it checks |
|---|---|
| `tests/test_models.py` | `JobPosting`: date is optional, a date must have a timezone, the object can't be changed |
| `tests/test_relevance.py` | ~30 titles (many real ones from our research) that must pass or be rejected, using the real `relevance.yaml` |
| `tests/test_workday.py` | The Workday fetcher with a **fake site**: parsing a real saved answer, paging, duplicates, retries on 429, no retry on 404, failing loudly on a changed API, **one half-empty posting is skipped (the real NVIDIA case) but mostly-bad pages fail**, loading the real company config, bad config entries fail only their own company |
| `tests/test_greenhouse.py` | The Greenhouse fetcher with a fake site and a saved real-format answer: calls the right URL, keeps only Israeli jobs, converts fields, posting time to UTC, fails loudly. Plus 16 location examples: Israeli places pass; `Chicago, IL`, `Lodi, CA`, `Remote` don't |
| `tests/fixtures/greenhouse_page.json` | A Greenhouse answer in the real format (one New York job, two Israeli jobs) |
| `tests/test_eightfold.py` | The Eightfold fetcher: sends domain + Israel location, converts a real-format position (ID, URL, Unix time), drops a non-Israeli job the site let through, reads all pages, **error inside the body** fails loudly, `enabled: false` companies are skipped |
| `tests/fixtures/eightfold_page.json` | An Eightfold answer in the real format (two Israeli positions, one in India) |
| `tests/test_lever.py` | The Lever fetcher: the right regional API (EU / global), unknown region rejected, converts a real-format posting (UUID, milliseconds → UTC), keeps Israel by country code **or** any Israeli location, fails loudly |
| `tests/fixtures/lever_postings.json` | A Lever answer in the real format (Jerusalem, Mumbai, and Munich + Petah Tikva) |
| `tests/test_ashby.py` | The Ashby fetcher: right URL, keeps **listed Israeli** jobs (by country or secondary location), converts a real-format job, fails loudly |
| `tests/fixtures/ashby_board.json` | An Ashby answer in the real format (Tel Aviv, New York, London + Tel Aviv, and a hidden job) |
| `tests/test_comeet.py` | The Comeet fetcher: URL with company ID + token, keeps public Israeli positions (by country or city), prefers the company's own job link, wrong token fails clearly, **unquoted YAML ID is caught** |
| `tests/fixtures/comeet_positions.json` | A Comeet answer in the real format (Herzliya, Kyiv, Tel Aviv by city, and an internal-only position) |
| `tests/test_apple.py` | The Apple fetcher with fake HTML pages built like Apple's (JSON inside `JSON.parse("...")`): asks for Israel page by page, reads all pages, converts a job (link, GMT date), drops non-Israel jobs, a redesigned page or new data format fails loudly |
| `tests/test_amazon.py` | The Amazon fetcher with a fake `search.json`: asks for Israel newest first, reads all pages (100 each), converts a real-format job (link, date), drops non-Israel jobs, reads Amazon dates (including the double space), an `error` in the answer or a changed format fails loudly |
| `tests/test_phenom.py` | The Phenom (Cisco) fetcher with fake HTML pages built like Cisco's (`phApp.ddo = {...}`): asks for Israel **without `s=1`**, reads all pages, converts a job, keeps a multi-location job (Zurich + Tel Aviv) and shows its Israeli place, drops other countries, a redesigned page fails loudly |
| `tests/test_repository.py` | The database, using a fresh **in-memory** database per test and a **fake clock**: new vs. seen jobs, `last_seen_at`, UTC times, one alert per job, the database's own rules (unique, foreign key, check), retrying failed sends, first-run detection, recent runs |
| `tests/test_messages.py` | Email text: the agreed subject format, one-line subjects, Israel time, summary with 0 / 1 / many jobs, health message |
| `tests/test_notifier.py` | Sending, with a **fake SMTP server**: correct From/To/Subject, plain text, Gmail address and port, **encrypt before login**, errors become `NotifyError`, reading `.env` |
| `tests/test_main.py` | **Whole runs** with fake sites, a real in-memory database and a fake notifier: first-run summary, one email per new relevant job, no email when nothing is new, one broken company doesn't stop the others, exactly one health email per problem (failures and drop to zero), a failed email is retried on the next run |
| `tests/fixtures/workday_intel_page.json` | A **saved real answer** from Intel's site, used by the tests |

### Special things to know
- **`httpx.MockTransport(handler)`:** requests go to our own function instead of the internet. Tests are fast, work offline, and can simulate any situation (busy site, broken format...).
- **`@pytest.fixture`:** a reusable test ingredient. A test that lists `rules` as a parameter receives a ready filter.
- **`@pytest.mark.parametrize`:** runs the same test once per value in a list (each title becomes its own test).
- **`pytest.raises(FetchError, match="429")`:** checks that the code raises this error, with this text in its message.
- **`tmp_path`:** a built-in pytest fixture that gives a temporary folder, deleted after the test.
- **`lambda request: ...`:** a tiny one-line function without a name, handy for simple fake sites.
- **`iter([...])` + `next(...)`:** returns the list's items one by one on each call: "first answer 429, second answer OK."
- **Fixtures (saved real data):** if the site's format changes, update the file and the tests show what broke (NFR-7).

---

## 16. Glossary of Python ideas

| Idea | One-line explanation | Used in |
|---|---|---|
| **Type hints** (`x: str`, `-> bool`) | Labels that say what type is expected. Not enforced by Python; they help humans and tools | everywhere |
| **dataclass** | Auto-generates `__init__`, `__repr__`, `__eq__` from a list of fields | models |
| **frozen / immutable** | The object can't be changed after creation | models |
| **Abstract class (ABC)** | A template class you can't create directly | fetchers/base |
| **@abstractmethod** | A method every child class must implement | fetchers/base |
| **Inheritance / `super()`** | A child class reuses and extends a parent class | fetchers/workday |
| **@classmethod / factory method** | A method on the class that creates objects (e.g. from a file) | relevance |
| **Custom exception** | Your own error type, so you can catch exactly that problem | fetchers/base |
| **`raise ... from error`** | Raise a new error while keeping the original cause | client, workday |
| **Dependency injection** | Pass in the tools a function uses (e.g. `sleep`), so tests can use fake ones | client, workday |
| **`*` (keyword-only)** | Parameters after `*` must be passed by name | client, workday |
| **`**kwargs` / `**dict`** | Collect named arguments / unpack a dict into named arguments | client, registry |
| **List comprehension** | `[f(x) for x in items]`, a short way to build a list | relevance |
| **`with` statement** | Automatically cleans up (closes files/connections) | relevance, registry |
| **Regular expression** | A pattern language for searching text | relevance |
| **Constants (CAPITALS)** | Values that don't change, kept in one place | client, workday |
| **`_private` names** | Convention: internal, don't use from outside | everywhere |
| **Strategy pattern** | Interchangeable classes behind one shared interface | fetchers |
| **Fail fast / fail loudly** | Stop with a clear error as soon as something is wrong | relevance, workday, registry |
| **Exponential back-off** | Wait longer after each failure: 2s, 4s, 8s... | client |
| **Repository pattern** | One module hides all database access behind simple methods | repository |
| **Transaction** | A group of changes saved all together, or not at all | repository |
| **SQL placeholders (`?`)** | Values passed separately from the SQL text, which prevents SQL injection | repository |
| **Foreign key / UNIQUE / CHECK** | Rules the database itself enforces on the data | schema.sql |
| **Index / partial index** | Makes searches fast / a rule that applies only to some rows | schema.sql |
| **Migration** | A script that upgrades an existing database to a new schema version, keeping its data | migrations/ |
| **Table rebuild** | SQLite's way to change a table's rules: new table → copy → drop old → rename | migrations/ |
| **Upsert (`ON CONFLICT DO NOTHING`)** | "Insert, unless it already exists," in one step | repository |
| **LEFT JOIN** | Combine two tables, keeping rows that have no match | repository |
| **Context manager (`__enter__`/`__exit__`)** | What makes `with` work: automatic cleanup | repository |
| **@staticmethod** | A helper method that uses neither `self` nor `cls` | repository |
| **In-memory database (`":memory:"`)** | A temporary database that disappears when closed, ideal for tests | tests |
| **SMTP / STARTTLS** | The email-sending protocol / upgrading the connection to encrypted before logging in | notifier |
| **Environment variables / `.env`** | Settings and secrets kept outside the code | notifier |
| **`if __name__ == "__main__":`** | Code that runs only when the file is run directly | notifier |
| **Separation of concerns** | Each part has one job (e.g. writing text vs. sending it) | messages, notifier |
| **Timezones (`ZoneInfo`)** | Convert UTC to local time correctly, including summer time | messages |
| **`match` / `case`** | Choose what to do by value; a clean alternative to long `if/elif` | main |
| **Generator expression + `next()`** | Find the first matching item without building a whole list | main |
| **Dict comprehension** | `{k: v for ... in ...}`, a short way to build a dictionary | registry |
| **`@property`** | A value that's read like a field but calculated each time | main |
| **Logging / log rotation** | Timestamped log lines in a file; old logs deleted automatically | main |
| **Exit code** | The number a program returns when it ends (0 = success) | main |
| **`python -m package` / `__main__.py`** | Run a package as a program | `__main__.py` |
| **`argparse`** | Read command-line options like `--no-jitter` | main |
| **Scheduled task** | The OS starts a program on a timer | install_task.ps1 |
