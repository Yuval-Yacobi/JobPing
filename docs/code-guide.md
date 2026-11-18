# JobPing — Code Guide

A guide to every code file: what it does, what each function does, which data
structures it uses (and why), and the special Python ideas you need to know.

> Kept up to date as the project grows. Last update: 2026-11-18 (build steps 1–3).

## Contents

1. [How the files work together](#1-how-the-files-work-together)
2. [`jobping/models.py`](#2-jobpingmodelspy) — the shared job format
3. [`jobping/relevance.py`](#3-jobpingrelevancepy) — the keyword filter
4. [`jobping/fetchers/base.py`](#4-jobpingfetchersbasepy) — the fetcher template
5. [`jobping/fetchers/client.py`](#5-jobpingfetchersclientpy) — polite HTTP requests
6. [`jobping/fetchers/workday.py`](#6-jobpingfetchersworkdaypy) — the Workday adapter
7. [`jobping/fetchers/registry.py`](#7-jobpingfetchersregistrypy) — builds fetchers from config
8. [Config files](#8-config-files)
9. [Tests](#9-tests)
10. [Glossary of Python ideas](#10-glossary-of-python-ideas)

---

## 1. How the files work together

```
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
```

Coming in later steps: the database (`repository.py`), email (`notifier.py`)
and the program that runs everything (`main.py`).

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
| `FetchError` | Our own exception type: "this site failed or returned data we don't understand." Later, the main program catches it per company, so **one broken company never stops the others** (NFR-4). |
| `Fetcher` | The abstract base class for all platform adapters. |
| `Fetcher.__init__(company)` | Stores the company key (`self.company`). |
| `Fetcher.fetch()` | **Abstract**: every child class must implement it. It returns a `list[JobPosting]` or raises `FetchError`. |

### Special things to know
- **Abstract class (`ABC`):** a class that is only a template. You can't create a `Fetcher()` directly, only a concrete child such as `WorkdayFetcher`.
- **`@abstractmethod`:** a method every child **must** write. If a child forgets `fetch()`, Python refuses to create it. This catches mistakes early.
- **Custom exception:** `class FetchError(Exception)` creates a new error type, so code can catch **exactly** site failures and not unrelated bugs.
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
| 429 | too many requests | wait, retry |
| 500–504 | temporary server problem | wait, retry |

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
| `PAGE_DELAY` | 1.0 | seconds between pages (politeness, NFR-2) |

### Functions

| Function | What it does |
|---|---|
| `__init__(company, client, *, host, tenant, site, facets, page_size, sleep)` | Stores the settings and builds the two addresses: the API URL (`https://{host}/wday/cxs/{tenant}/{site}/jobs`) and the base URL for job links. |
| `fetch()` | The main loop: reads page after page until a page is empty or the total is reached. Takes `total` from **page 1 only** (a Workday quirk). Stores jobs by ID to avoid duplicates. Pauses between pages. Stops with an error above 2,000 jobs. |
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

## 7. `jobping/fetchers/registry.py`

### General summary
Reads `config/companies.yaml` and creates the right fetcher for each company:
**"config per company"** (ADR-001 §3.1). Adding a company on a supported platform
needs no code (NFR-5).

### Functions

| Function | What it does |
|---|---|
| `load_fetchers(path, client)` | Reads the YAML. For each company: takes out `key`, `platform` and `name`, finds the class for the platform in `PLATFORMS`, and creates the fetcher with the remaining settings. An unknown platform → `ValueError` (fail fast). |

### Data structures

| Structure | Where | Why |
|---|---|---|
| **dict** `PLATFORMS` (name → class) | `{"workday": WorkdayFetcher}` | A **lookup table**: choose the class by name in O(1), with no long `if/elif` chain. A new platform = one new line. |
| **dict** copy `settings = dict(entry)` | inside the loop | `.pop()` removes keys, so we work on a **copy** and never change the original config data. |
| **list** `fetchers` | the result | One fetcher per company, in config order. |

### Special things to know
- **Classes are values in Python:** `WorkdayFetcher` (without `()`) is the class itself, stored in a dict and called later to create an object.
- **`**settings`:** unpacks a dict into named arguments: `{"host": "x"}` becomes `host="x"`. One line can create any fetcher, whatever its settings.
- **`dict.pop(key)`:** removes a key and returns its value. `pop("name", None)` returns `None` instead of an error when the key is missing.
- **`type[Fetcher]`:** a type hint meaning "a class that is Fetcher or a child of it."

---

## 8. Config files

| File | What it holds | Notes |
|---|---|---|
| `config/relevance.yaml` | The three keyword lists: `level`, `field`, `exclude` | Edit to change what counts as relevant. No code change. |
| `config/companies.yaml` | The companies to watch: `key`, `name`, `platform` + platform settings | `key` is stored in the database, so **never change it**. The Workday `facets` are the location filters (Intel: 4 cities; NVIDIA: Israel). |

**Why YAML?** It's easy for humans to read and edit, it supports comments, and it maps directly to Python lists and dicts.

---

## 9. Tests

Run all tests: `.venv\Scripts\python.exe -m pytest -v`

| File | What it checks |
|---|---|
| `tests/test_models.py` | `JobPosting`: date is optional, a date must have a timezone, the object can't be changed |
| `tests/test_relevance.py` | ~30 titles (many real ones from our research) that must pass or be rejected, using the real `relevance.yaml` |
| `tests/test_workday.py` | The Workday fetcher with a **fake site**: parsing a real saved answer, paging, duplicates, retries on 429, no retry on 404, failing loudly on a changed API, loading the real company config |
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

## 10. Glossary of Python ideas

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
