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

## Recommended order (to be decided together)

1. **Workday companies:** config only, no new code. Proves NFR-5 ("a new company is configuration only").
2. **Greenhouse adapter:** one class covers 7 companies, through an **official** public API.
3. **Eightfold adapter:** Amdocs now, and Microsoft/Qualcomm if they ever stop blocking.
4. **Unknown companies:** manual browser checks for the ones the user cares about most.
5. **Own-system giants** (Amazon, Google, Apple, Meta, IBM): one-off adapters, later.
