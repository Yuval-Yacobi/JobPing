# Research: Hiring Platforms of Israeli Tech Companies (Phase 2)

> Date: 2026-11-18 · Method: live checks with JobPing's honest User-Agent. For each company:
> (1) fetch its careers page, following redirects, and search the HTML for platform fingerprints;
> (2) query official public job-board APIs (Greenhouse, Ashby, Lever, SmartRecruiters) and confirm
> the board's **company name**; (3) call the platform's job API and count **jobs in Israel**
> (all jobs, not only student jobs).
> Purpose: decide which adapters to build, and in which order.

## Summary by platform

| Platform | Companies (jobs in Israel found) | Adapter status | Effort to add |
|---|---|---|---|
| **Workday** | Salesforce (~18), Marvell (~9), Applied Materials (many), KLA (many), Cadence (~3), Palo Alto Networks (~117 search hits, includes CyberArk), Broadcom (0 found, to check) | ✅ **Already built** | **Config only**: find each company's Israel filter ID |
| **Greenhouse** | Wiz (29), AppsFlyer (28), Payoneer (22), JFrog (21), Riskified (18), Taboola (13), NICE (9) | ❌ new adapter | Low. Official, documented public API (`boards-api.greenhouse.io`) |
| **Eightfold** | Amdocs (API works ✅), Qualcomm (`429` blocked), HP (API path not found), Microsoft (`429` blocked) | ❌ new adapter | Medium. Same API as Microsoft (research §2). Works for Amdocs today |
| **Company's own system** | Amazon (public JSON search API works), Google, Apple, Meta, IBM | ❌ one adapter **per company** | Medium–high each. Meta likely hard |
| **Other platforms (1 company each)** | Synopsys (Avature), Dell (Oracle HCM), Western Digital (SmartRecruiters, 0 Israel jobs) | ❌ | One adapter per company, low value |
| **Unknown** (page is JavaScript-only, or blocks bots) | Mobileye, Check Point (403), Wix, Monday.com, Fiverr (403), Playtika, SolarEdge (403), Tower (careers page 404), Lightricks, Teads/Outbrain, Elbit, Rafael, IAI, SanDisk | ❓ | Needs a manual browser check (DevTools → Network), as done for Microsoft |

## Verified details

### Workday (tenant / site confirmed with a live API call)

| Company | host | tenant | site |
|---|---|---|---|
| Salesforce | `salesforce.wd12.myworkdayjobs.com` | `salesforce` | `External_Career_Site` |
| Marvell | `marvell.wd1.myworkdayjobs.com` | `marvell` | `MarvellCareers` |
| Applied Materials | `amat.wd1.myworkdayjobs.com` | `amat` | `External` |
| KLA | `kla.wd1.myworkdayjobs.com` | `kla` | `Search` |
| Cadence | `cadence.wd1.myworkdayjobs.com` | `cadence` | `External_Careers` |
| Broadcom | `broadcom.wd1.myworkdayjobs.com` | `broadcom` | `External_Career` |
| Palo Alto Networks | `paloaltonetworks.wd5.myworkdayjobs.com` | `paloaltonetworks` | `panwexternalcareers` |

The Israel filter IDs (facets) still need to be looked up per company, as was done for Intel and NVIDIA.

### Greenhouse (board token → confirmed company name)

| Token | Board name | Total jobs | In Israel |
|---|---|---|---|
| `wizinc` | Wiz, Inc. | 104 | 29 |
| `appsflyer` | AppsFlyer | 56 | 28 |
| `payoneer` | Payoneer | 102 | 22 |
| `jfrog` | JFrog | 77 | 21 |
| `riskified` | Riskified | 43 | 18 |
| `taboola` | Taboola | 59 | 13 |
| `nice` | NICE | 118 | 9 |

⚠️ **Lesson: a name guess can hit the wrong company.** The token `iai` is "i.AI", not Israel Aerospace Industries. The token `hp` is HP's, but it has 0 Israel jobs. The token `wiz` is empty; the real one is `wizinc`. **Always confirm the board's name.**

### Other findings
- **CyberArk** was acquired by Palo Alto Networks: its careers site redirects to Palo Alto, and its jobs appear on Palo Alto's Workday (e.g. "Privileged Cloud Digital Vault - Idira").
- **Outbrain** merged with Teads: its careers page redirects to Teads.
- **Eightfold:** Amdocs's `/api/pcsx/search` answers `200` with the same format as Microsoft's, while Qualcomm's answers `429` (like Microsoft). So the blocking is per company, not per platform.
- **Amazon:** `amazon.jobs/en/search.json` answers with JSON. The Israel filter parameter still needs to be found (the one tried returned all 10,000 jobs).

## Browser checks by the user (resolving "unknown" companies)

| Company | What the user sent | Finding | Status |
|---|---|---|---|
| Mobileye | `careers.mobileye.com/jobs` + one job link (`.../jobs/<name>/<uuid>`) | The custom site's HTML links to `jobs.eu.lever.co/mobileye/...`: **Lever, EU region**. The job's UUID matches a Lever posting ID. 173 jobs, **146 in Israel** (`country: "IL"`). | ✅ Added (Lever adapter) |
| Monday.com | `monday.com/careers/<uuid>` | Page links to `jobs.ashbyhq.com/monday.com`: **Ashby**. 132 jobs, **56 in Israel** (`addressCountry: "Israel"`). | ✅ Added (Ashby adapter) |
| Playtika | job link `playtika.com/position/?gh_jid=5033637101` | `gh_jid` = Greenhouse job ID; the page embeds board `playtikaltd` ("Playtika Ltd"). 10 jobs, 8 in Israel. | ✅ Added (config only) |
| Lightricks | `ltx.io/careers` (Lightricks → LTX) | The page's JavaScript: `var API = "https://boards-api.greenhouse.io/v1/boards/" + BOARD`, `BOARD = "ltx"`. 8 jobs, 6 in Israel. | ✅ Added (config only) |
| Teads (Outbrain) | job link `job-boards.eu.greenhouse.io/teads1/...` | Greenhouse EU board `teads1`, served by the **normal** API (`boards-api.eu.greenhouse.io` does not exist). 47 jobs, 2 in Israel. | ✅ Added (config only) |
| Fiverr | job link `fiverr.com/jobs/NTQuRDZG` | `NTQuRDZG` is base64 for `54.D6F`, a **Comeet** position ID. fiverr.com blocks bots (403). Needs the company's Comeet ID + token. | ⏳ DevTools check |
| SolarEdge | `...open-positions?position=comeet-A737B` | **Comeet**; the ID isn't in the page HTML (loaded by JavaScript). | ⏳ DevTools check |
| Wix | `careers.wix.com/position/oracle-<uuid>-T…` | Custom site; IDs start with `oracle-` (Oracle recruiting behind it?). | ⏳ DevTools check |
| Tower | `careers.towersemi.com/job-description/?job_id=9794` | Custom site, no platform fingerprint. | ⏳ DevTools check |
| Elbit | `elbitsystemscareer.com/job/?jid=21226` (has a students category) | Custom site, no platform fingerprint. | ⏳ DevTools check |
| SanDisk | `avature.sandisk.com/Careers` | **Avature**. | Later |
| Check Point | `careers.checkpoint.com/jobs/1053762/...` | 403 to automated requests. | 🚫 Blocked |
| Rafael | `career.rafael.co.il/job/12614/` | Bot protection (HTTP 247). | 🚫 Blocked |
| IAI | `jobs.iai.co.il/job/76044732/` | Doesn't answer automated requests (timeout). | 🚫 Blocked |

Side finding: Mobileye's page also links to **Mentee Robotics** jobs on **Comeet** (`comeet.com/jobs/mentee_robotics/...`).

## Pass 4: more companies on supported platforms (2026-11-18)

Tried ~90 board-name guesses for ~80 companies against the official Greenhouse, Lever
(global + EU) and Ashby APIs, confirming the board's company name, plus ~20 Workday
address guesses. **28 companies added** (config only), on the user's choice ("add all"):

- **Greenhouse (23):** Cato Networks (37 jobs in Israel), Similarweb (25), SentinelOne
  (`sentinellabs`, 20), Gong (`gongio`, 14), Navan (`tripactions`, 13), Via (11),
  Transmit Security (8), Axonius, Forter, Yotpo, MongoDB (7 each), Orca Security, Datadog (4),
  BigID (3), Elastic, Okta (2), Optimove, Island, Fireblocks, Augury, Torq, Salt Security, Zscaler (1)
- **Ashby (4):** Lemonade (21), Moon Active (18), Snowflake (2), Redis (1)
- **Workday (1):** Philips (9). ⚠️ Its Israel ID (`6e1b2a93...`) is **not** the shared
  `0845...d89a`, which corrects the earlier assumption that all Workday companies share it.

Not added (0 Israel jobs or empty board): Armis, HiBob, Melio, Pagaya, Bringg, Cloudflare, Deel.

### ⚠️ Lesson: research traffic can hurt the real runs
Most Workday guesses answered **`429 Too Many Requests`**, and right afterwards the real
JobPing run also got `429` from **Intel, NVIDIA, Applied Materials, KLA, Cadence and Palo
Alto**. Workday seems to rate-limit per client **across all its customers** (shared
infrastructure), so a burst of research requests "used up" JobPing's allowance. In future:
space out research requests to Workday, and don't run research right before a scheduled run.

**Follow-up (16:03 run):** with no research traffic at all, KLA and Palo Alto still got
`429`: JobPing's own ~45 Workday requests in ~2 minutes (NVIDIA alone is 20 pages) were
now too many. **Fix:** 2.5s before every Workday request (was 1s between pages only), and
a 429 now waits 30s and is retried once (was 2s/4s quick retries).

## Pass 5: Israeli startups (2026-11-18)

Tried ~110 board names of Israeli startups (cyber, AI/dev tools, fintech, health, mobility)
against Greenhouse, Lever and Ashby, slowly (~1 request/second, no Workday), finishing
before a scheduled run. **10 added:**

| Company | Platform | Jobs in Israel |
|---|---|---|
| Eleos Health | Greenhouse `eleoshealth` | 9 |
| Cloudinary | Lever (global) `cloudinary`, confirmed by job descriptions | 5 |
| Apiiro | Greenhouse | 4 |
| HoneyBook | Ashby | 4 |
| Cymulate | Greenhouse | 3 |
| Duda, Nanit | Greenhouse | 2 each |
| Token Security, SafeBreach, Obligo | Greenhouse | 1 each |

Skipped: Sentra (Ashby, 0 in Israel), Lightrun (empty board).

**Finding: most Israeli startups are NOT on Greenhouse/Lever/Ashby.** About 100 of the
110 names had no board on any of them. Together with Fiverr and SolarEdge (pass 3), this
points to **Comeet**, an Israeli hiring platform, as the most common one among Israeli
startups. A Comeet adapter is the biggest remaining opportunity. Its API needs each
company's Comeet ID and public token, which have to be found per company.

## Pass 6: Comeet (2026-11-18)

**How it works:** Comeet's documented Careers API,
`GET https://www.comeet.co/careers-api/2.0/company/{company_uid}/positions?token={token}`,
returns a list of positions with `location.country`. A wrong token → HTTP 400
"Account uid or token are not valid". A company's public page
`comeet.com/jobs/<name>/<company_uid>` embeds both the ID (in its address) and the token.

**Finding companies:** a company's page can't be found by name alone (no ID → 404).
Web searches limited to comeet.com found public job links (which contain the company
ID) for Israeli companies. A script then read each token from the public page, confirmed
the company name, and counted Israel jobs through the API.

**Added (25 companies, 470 jobs in Israel):** CommIT (49), VAST Data (44), DriveNets (39),
Dream (36), Kela (31), SolarEdge (27), Upwind (25), Paragon (19), Fetcherr (18),
Exodigo, Pentera, Noma Security (16 each), Claroty, Global-e (15), CEVA (14), Classiq (13),
Earnix (12), Mentee Robotics, Zenity (11), Silverfort (10), Fiverr (9), OX Security (8),
AI21 Labs, Qodo, A Security (4).

**Not added:** Unleash, Galaxy (0 jobs); Tabnine, Caja (no token on their page).

## Pass 7: more Comeet companies (2026-11-18)

Same method (web search for public Comeet links → token from the public page → API).
**19 added:** abra (102 jobs in Israel), Team8 (39, its portfolio startups), Quantum Machines (25),
INFINIDAT (18), Majestic Labs (17), Samsung R&D Israel (15), AllCloud (15), Port (11),
Coralogix (10), Cognyte (9), Nuvoton Israel (9), Rapyd (8), BIScience (4), Checkmarx (3),
Webbing (2), Surecomp, HyperGuest, Bluewhite, AlgoSec (1 each).

**Not added (yet):** Vimeo, LIQUiDITY, env0, Green Invoice. The first try timed out; a retry
(60s timeout) loaded the pages, but they have **no token**, because these companies currently have
**no open positions** (their pages say so). Worth retrying in the future;
ThriveDX, PTC (no token on their page). Deloitte and Somekh Chaikin (KPMG) skipped on
purpose: accounting firms, not tech companies.

**Total after pass 7: 103 companies, 44 of them on Comeet.**

## Pass 8: Google, Apple, Meta, Viber (2026-11-18, the user's request)

| Company | Finding | Decision |
|---|---|---|
| **Apple** | Own site. `jobs.apple.com/en-il/search?location=israel-ISR&page=N` embeds the results as JSON (`window.__staticRouterHydrationData = JSON.parse("...")` → `loaderData.search.searchResults`, `totalRecords`). 134 entries = **100 real jobs** (the same job is listed more than once with different id suffixes). Real posting time (`postDateInGMT`). | ✅ Added (`fetchers/apple.py`). 4 relevant student jobs on day one. |
| **Google** | Own site. The old API (`careers.google.com/api/v3/search`) is gone (404). The results page embeds jobs (67 in Israel), **but `robots.txt` says `Disallow: /about/careers/applications/jobs/results`**. | 🚫 Not added: respecting robots.txt (ADR-001). |
| **Meta** | `metacareers.com`: jobs load through private GraphQL calls; almost nothing in the page. | ❌ Not realistic. |
| **Rakuten Viber** | `viber.com/en/careers` shows no platform fingerprint. Jobs exist in Ramat Gan (per LinkedIn). | ⏳ Needs the user's browser check (one job link). |

## Pass 9: Amazon, IBM, Cisco, Dell, HP (2026-12-04, the user's request)

A few polite requests per company; robots.txt checked for each one.

| Company | Finding | Decision |
|---|---|---|
| **Amazon** | Own site. `www.amazon.jobs/en/search.json?normalized_country_code[]=ISR&result_limit=100&offset=N&sort=recent` → `{"error", "hits", "jobs"}`. **156 jobs** in Israel (Haifa, Tel Aviv: Annapurna Labs, AWS, Prime Video). robots.txt disallows only `/internal`. Dates are days only (`"December  3, 2026"`). | ✅ Added (`fetchers/amazon.py`). **8 relevant student jobs** on day one. |
| **Cisco** | Phenom. `careers.cisco.com/global/en/search-results?qcountry=Israel&from=N` embeds `phApp.ddo = {...}` → `eagerLoadRefineSearch.totalHits` + `data.jobs` (10 per page). **49 jobs** (Tel Aviv, Caesarea). ⚠️ Adding `&s=1` drops the country filter (1,382 jobs). Some jobs are multi-location (listed as Zurich, also in Tel Aviv). Apply links go to Workday, but **we read Phenom, so no extra Workday traffic**. robots.txt doesn't disallow search results. | ✅ Added (`fetchers/phenom.py`, usable for other Phenom companies). |
| **HP** | `jobs.hp.com` is a WordPress page around **Eightfold** at `apply.hp.com` (domain `hp.com`). **13 jobs** (Ness Ziona, Kiryat Gat: HP Indigo). robots.txt **explicitly allows** `/api/pcsx`. | ✅ Added: **config only** (existing Eightfold adapter). |
| **IBM** | Own search API (`www-api.ibm.com/search/api/v2`, Elasticsearch-style) works, but **0 jobs** in Israel (searched by country and by Haifa / Tel Aviv / Petah Tikva / Rehovot). | ⏸️ Skipped for now: an adapter with nothing to find. Re-check later. |
| **Dell** | `jobs.dell.com` redirects to **Oracle Recruiting** (`enterpriseplatform.dell.com/hcmUI/CandidateExperience`). Not tested further. | ⏳ Later: a new platform, worth researching on its own (other companies may use it too). |

**Total after pass 9: 107 companies.**

## Recommended order (to be decided together)

1. **Workday companies:** config only, no new code. Proves NFR-5 ("a new company is configuration only").
2. **Greenhouse adapter:** one class covers 7 companies, through an **official** public API.
3. **Eightfold adapter:** Amdocs now, and Microsoft/Qualcomm if they ever stop blocking.
4. **Unknown companies:** manual browser checks for the ones the user cares about most.
5. **Own-system giants** (Amazon, Google, Apple, Meta, IBM): one-off adapters, later.
