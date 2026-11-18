# Research: How the Target Careers Sites Serve Job Data

> Date: 2026-11-11 · Method: inspected each site's public endpoints with `curl`, using a few requests only.
> Purpose: input for **ADR-001 (how JobPing fetches job data)**.

## Summary

| Company | Platform | Data source | Status |
|---|---|---|---|
| Intel | **Workday** | JSON API (`/wday/cxs/...`) | ✅ Verified |
| NVIDIA | **Workday** | JSON API (`/wday/cxs/...`), same as Intel | ✅ Verified |
| Microsoft | **Eightfold** (`apply.careers.microsoft.com`) | JSON API (`GET /api/pcsx/search`) | 🟡 Request format confirmed in the browser. Response format not documented yet. Rejects automated `curl` requests with `429`. |

**Key finding:** two of our three companies run on the same ATS (Workday). One Workday adapter, configured per company, covers both. This supports NFR-5: a new Workday company is configuration only.

---

## 1. Workday (Intel, NVIDIA)

### Endpoint

```
POST https://{host}/wday/cxs/{tenant}/{site}/jobs
Content-Type: application/json

{"appliedFacets": {...}, "limit": 20, "offset": 0, "searchText": ""}
```

| Company | host | tenant | site |
|---|---|---|---|
| Intel | `intel.wd1.myworkdayjobs.com` | `intel` | `External` |
| NVIDIA | `nvidia.wd5.myworkdayjobs.com` | `nvidia` | `NVIDIAExternalCareerSite` |

- **Paging:** `offset` + `limit` (20 per page). The response has a `total`.
- **Search:** `searchText` (free text).
- **Filtering:** `appliedFacets` maps a facet name to a list of IDs. The response's `facets` array lists the available filters and their IDs.

### Example list response (trimmed)

```json
{
  "total": 2,
  "jobPostings": [
    {
      "title": "Practical Engineering Student -  Kiryat Gat",
      "externalPath": "/job/Israel-Kiryat-Gat/Practical-Engineering-Student----Kiryat-Gat_JR0281401",
      "locationsText": "Israel, Kiryat-Gat",
      "postedOn": "Posted 2 Days Ago",
      "bulletFields": ["JR0281401"]
    }
  ],
  "facets": [ ... ]
}
```

### Filtering to Israel: the two companies differ

| | NVIDIA | Intel |
|---|---|---|
| Country-level facet? | ✅ `locationHierarchy1` → `Israel` = `2fcb99c455831013ea52bbe14cf9326c` (≈410 jobs) | ❌ No country facet. Only per-city `locations` IDs (Haifa, Jerusalem, Kiryat-Gat, Petah-Tikva) |

So "same platform" does **not** mean "identical config". Options for Intel:
1. List every Israeli city ID. This is fragile: a new office means a missing city.
2. Fetch everything (~880 jobs ≈ 44 pages) and filter ourselves on `locationsText` starting with `"Israel"`.
3. Combine `searchText` with filtering on our side.

→ ✅ **Decided: option 4, a hybrid.** Normal polls use the known Israeli city IDs (fast, 1–2 requests). Once a day, a full scan (all pages, filtered on our side by `locationsText`) checks for Israel jobs in cities we don't filter on. If it finds any, it alerts the user to add the new city ID. This applies the idea behind FR-8: detect silent misses. To be recorded in ADR-001.

### Unique job ID
- `bulletFields[0]` (e.g. `JR0281401`), also embedded at the end of `externalPath`. This is the **requisition ID**.
- The job detail endpoint also exposes it as `jobReqId`, plus an internal `id`.
- Candidate key: `(company, jobReqId)`.

### Job detail endpoint

```
GET https://{host}/wday/cxs/{tenant}/{site}{externalPath}
```
It returns `jobPostingInfo` with: `jobDescription` (HTML), `location`, `country.alpha2Code` (= `IL`), `startDate`, `timeType`, and `externalUrl`, a direct link to the job that we can put in the email.

### Pitfalls found
- ⚠️ **`postedOn` is relative text** ("Posted Today", "Posted 30+ Days Ago"), not a date. **We must record our own `first_seen_at` timestamp.** This is a strong argument for storing state in a database.
- ⚠️ Without filters, NVIDIA reports `total: 2000`, which looks like a cap. Always filter to reduce the result size.
- ⚠️ **`total` is only sent on the first page.** Later pages return `total: 0`. The fetcher reads the total from page 1 only (verified 2026-11-18).
- ⚠️ Jobs in several cities have `locationsText` like `"2 Locations"` instead of a city name. This matters for Intel's daily full scan (filtering on our side by "starts with Israel" would miss them).
- Facet IDs are opaque hashes and could change. Validate them at startup, or look them up by name.

### robots.txt
Both allow `/{site}/` and only disallow unrelated paths. `/wday/cxs/` is not disallowed. Each also publishes a **`siteMap.xml`** that lists all postings. That is an alternative data source to consider.

---

## 2. Eightfold (Microsoft)

- `careers.microsoft.com` and `jobs.careers.microsoft.com` redirect to **`apply.careers.microsoft.com`**, which runs on the Eightfold "PCSX" platform.
- `GET /api/apply/v2/jobs?...` → `403 {"message": "Not authorized for PCSX"}` (old API, disabled for this site).
- `GET /api/pcsx/search?domain=microsoft.com&query=...&location=Israel&start=0` → **`429 Too Many Requests`**. The endpoint exists, but rate limiting is strict.
- robots.txt **explicitly allows** `/api/pcsx` and `/api/apply`.

### Verified request (captured by the user in browser DevTools)

```
GET https://apply.careers.microsoft.com/api/pcsx/search
    ?domain=microsoft.com
    &query=
    &location=Israel
    &start=0
    &sort_by=distance
    &filter_include_remote=1
```

| Parameter | Meaning (inferred) |
|---|---|
| `domain` | Which company's board (Eightfold hosts many companies). Fixed: `microsoft.com` |
| `query` | Free-text search (empty = all) |
| `location` | Location filter. Country name works (`Israel`), so no city list is needed, unlike Intel |
| `start` | Paging offset |
| `sort_by` | Sort order. The site defaults to `distance`. **[OPEN]** Is a newest-first option available? |
| `filter_include_remote` | `1` also includes remote jobs. **[OPEN]** Do we want remote jobs? |

### Example response (one position, captured by the user)

```json
{
  "status": 200,
  "error": { "message": "", "body": "" },
  "data": {
    "positions": [
      {
        "id": 1970393557044256,
        "displayJobId": "200062916",
        "name": "Principal Software Engineer - CTO OFFICE",
        "locations": ["Israel, Multiple Locations, Multiple Locations"],
        "standardizedLocations": ["IL"],
        "postedTs": 1793682912,
        "creationTs": 1792522664,
        "department": "Software Engineering",
        "workLocationOption": "onsite",
        "atsJobId": "200062916",
        "positionUrl": "/careers/job/1970393557044256"
      }
    ]
  }
}
```

### Field notes

| Field | Use in JobPing |
|---|---|
| `name` | Job title, for relevance matching (§5) |
| `atsJobId` / `displayJobId` | **Unique job ID.** It is the ID in Microsoft's own hiring system and is shown to candidates. Candidate key: `(microsoft, atsJobId)` |
| `id` | Eightfold's internal ID. Used in `positionUrl` |
| `postedTs` | ✅ **A real Unix timestamp** (e.g. `1793682912` = 2026-11-03 05:15 UTC), unlike Workday's "Posted 2 Days Ago" |
| `creationTs` | When the requisition was created (it can come weeks before posting) |
| `standardizedLocations` | ISO country codes (`IL`), a reliable way to double-check the Israel filter |
| `department` | Bonus signal for relevance (e.g. "Software Engineering") |
| `positionUrl` | Relative link. Full URL = `https://apply.careers.microsoft.com` + `positionUrl` |

- The status and error fields sit **inside** the body (`"status": 200`, `"error": {...}`). The parser should check them, not just the HTTP status code.
- **TODO:** total count and page size (not in the captured snippet). Is there a newest-first `sort_by` value?

### Python client test (2026-11-18)
A single plain request from Python (`httpx`), with JobPing's honest User-Agent, got **`429 Please try again later`** with no `Retry-After` header. The same URL works in a normal browser. So Microsoft blocks automated clients, not just high request rates. Per ADR-001 Q-C, Microsoft is **best-effort**: built in step 7, and revisited then.

### Implications
- Microsoft is our **"hard" source**: different platform, strict rate limiting, response format still unknown.
- Our polling must be gentle (NFR-2): one request per interval, back off on `429`, and respect `Retry-After` if present.
- **TODO (manual):** open `https://apply.careers.microsoft.com/careers?lc=Israel` in a browser with DevTools → Network → Fetch/XHR. Record the exact search request (URL and parameters) and a sample of the response JSON, including the job ID field.

---

## 3. Implications for the architecture

1. **Adapter per platform, config per company** (Strategy pattern): `WorkdayFetcher(host, tenant, site, filters)` and `EightfoldFetcher(domain, ...)`.
2. **Normalize** every source into one internal `JobPosting` model (company, external_id, title, location, url, first_seen_at).
3. **Store state ourselves**: the sites don't give real posting dates, so "new" means "not in our DB".
4. **Isolate failures and use backoff per source** (NFR-4), especially for Microsoft.
5. **No headless browser needed so far.** All three sources have JSON APIs.
