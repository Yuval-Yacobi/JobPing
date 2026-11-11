# ADR-001: How JobPing Fetches Job Data

- **Status:** Accepted
- **Date:** 2026-11-11
- **Related:** [requirements.md](../requirements.md) (FR-1, FR-8, NFR-2, NFR-4, NFR-5), [careers-sites research](../research/careers-sites.md)

## Context

JobPing must collect job postings from Intel, NVIDIA and Microsoft every 15–30 minutes (FR-1, NFR-1).

Research showed:
- **Intel and NVIDIA** both use **Workday**. Each exposes a JSON API (`POST /wday/cxs/{tenant}/{site}/jobs`).
- **Microsoft** uses **Eightfold**. It exposes a JSON API (`GET /api/pcsx/search`), but it rejected our automated `curl` requests with `429`.
- Each platform returns the same information in a **different format** (field names, ID format, date format).
- All three sites' `robots.txt` files allow the API paths we need.

## Options Considered

| # | Option | Pros | Cons |
|---|---|---|---|
| 1 | **Parse the HTML pages** (requests + BeautifulSoup) | Simple, works on any static site | These pages are rendered by JavaScript, so the raw HTML has no jobs. Breaks whenever the page design changes. |
| 2 | **Headless browser** (Playwright / Selenium) | Sees exactly what a user sees, works on any site | Slow and heavy (a whole browser per run). Hard to host for free. Still breaks when the design changes. |
| 3 | **Call the sites' JSON APIs directly** | Fast, small, structured data with stable IDs. No browser. | The APIs are undocumented and can change without notice. Each platform needs its own code. |
| 4 | **Sitemaps** (`siteMap.xml`) | Official, meant for bots | Lists URLs only, with no title or location, so each job needs another request. Workday only; Microsoft has none. |
| 5 | **Third-party job aggregators** (LinkedIn etc.) | One source for all companies | Delayed (defeats the purpose of fast alerts), against their ToS, and teaches us little. |

## Decision

**Option 3: call each platform's JSON API, with one adapter per platform.**

### 3.1 Adapter per platform, config per company (Strategy pattern)

```
                 ┌───────────────────┐
                 │  Fetcher (interface)│   fetch() -> list[JobPosting]
                 └─────────┬─────────┘
             ┌─────────────┴─────────────┐
   ┌─────────▼─────────┐       ┌─────────▼─────────┐
   │  WorkdayFetcher   │       │  EightfoldFetcher │
   └─────────┬─────────┘       └─────────┬─────────┘
      config │                     config │
   ┌─────────┴─────────┐         ┌────────┴────────┐
   │ Intel  │  NVIDIA  │         │    Microsoft    │
   └────────┴──────────┘         └─────────────────┘
```

- Each company is an **entry in a config file**: platform, host, tenant, site and location filters.
- Adding another Workday company needs **config only** (NFR-5).
- Adding a new platform means writing **one new adapter class**. Nothing else changes.

### 3.2 Normalization: one internal `JobPosting` model

Every adapter converts its platform's format into the same model, so the rest of the system (relevance filter, database, email) never knows which site a job came from.

| `JobPosting` field | Workday source | Eightfold source |
|---|---|---|
| `company` | from config | from config |
| `external_id` | `bulletFields[0]` (e.g. `JR0281401`) | `atsJobId` (e.g. `200062916`) |
| `title` | `title` | `name` |
| `location` | `locationsText` | `locations[0]` |
| `url` | `https://{host}/{site}` + `externalPath` | `https://apply.careers.microsoft.com` + `positionUrl` |
| `posted_at` | not available ("Posted 2 Days Ago" text) → `None` | `postedTs` (Unix timestamp) |

`first_seen_at` (when JobPing first saw the job) is set by **our** system, not by the adapter. It is the only date that is reliable for every source.

### 3.3 Israel filtering per platform

- **NVIDIA:** country facet `locationHierarchy1 = Israel`.
- **Microsoft:** `location=Israel`, double-checked with `standardizedLocations` containing `"IL"`.
- **Intel (hybrid):** normal polls use the known Israeli city facet IDs. **Once a day**, a full scan (all pages, filtered on our side by `locationsText` starting with `"Israel"`) checks for Israel jobs in cities we don't filter on. If it finds any, it alerts the user (applying FR-8's idea of detecting silent misses).

### 3.4 Being a polite client (NFR-2)

- One poll per company per interval, plus **random jitter** so requests don't arrive at exact times.
- A short delay between page requests.
- On `429` or `5xx`: **exponential back-off** (wait 1×, 2×, 4×, ...), and honor the `Retry-After` header if the site sends one.
- Timeouts on every request. **One company failing never stops the others** (NFR-4).
- No disguising: we don't pretend to be a browser or rotate IPs to get around blocking. Every request identifies itself honestly with `User-Agent: JobPing/0.1 (+https://github.com/Yuval-Yacobi/JobPing)`.
- HTTP client: **`httpx`**, with an explicit timeout on every request.

### 3.5 Detecting broken adapters (FR-8)

An adapter is considered **unhealthy**, and the user gets an email, when any of these happens:
- **3 consecutive** failed runs (about 1–1.5 hours at our polling interval)
- A run returns **0 postings** when the previous run returned many
- The response is missing expected fields (the API changed)

## Consequences

**Positive**
- Fast and lightweight: a few small JSON requests per run, no browser. Easy to host for free later.
- Structured data with stable IDs makes "is this new?" exact.
- Clean extension point: new companies via config, new platforms via one class.
- Adapters can be tested offline with saved JSON responses (NFR-7).

**Negative / Risks**
- **Undocumented APIs can change without warning.** Mitigation: the health checks in §3.5 and fixture tests that make breakages obvious.
- **Microsoft may block automated clients.** Mitigation: verify early with a short Python test against the API. If it's blocked, Microsoft is **best-effort in v1**: failures are logged and alerted per §3.5, and the decision is revisited.
- **Intel's city list needs occasional maintenance.** Mitigation: the daily full scan tells us when.
- **Workday gives no real posting date**, so for Intel/NVIDIA "new" means "new to JobPing." Acceptable at our 15–30 minute polling interval.

## Resolved Questions

| # | Question | Decision | Why |
|---|---|---|---|
| Q-A | `User-Agent` value | `JobPing/0.1 (+https://github.com/Yuval-Yacobi/JobPing)` | Transparent: site owners can see who we are and how to reach us. |
| Q-B | Consecutive failures before alerting | 3 runs | About 1–1.5 hours. Avoids false alarms from one-off network errors. |
| Q-C | Microsoft rejecting automated clients | Test early. If blocked, best-effort in v1 | Doesn't block progress on Intel/NVIDIA, and we don't get around their protection. |
| Q-D | HTTP library | `httpx` | Modern, built-in timeouts, and async support if we want parallel fetching later. |
