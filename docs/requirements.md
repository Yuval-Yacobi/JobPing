# JobPing — Requirements Specification

> Status: **DRAFT v0.2**. Items marked **[OPEN]** need a decision before we design the architecture.

## 1. Purpose

JobPing watches the careers sites of **many tech companies that hire in Israel**. When a new job posting relevant to a Computer Science student appears in Israel, it sends an email alert, so the user can apply early.

## 2. Scope (v1)

| In scope | Out of scope (for now) |
|---|---|
| Companies: **many tech companies hiring in Israel** (the goal). **Phase 1:** Intel, NVIDIA, Microsoft, until the whole system works end to end. **Phase 2:** research which hiring platforms Israeli companies use, build the company list together, and add adapters and companies. ✅ *Decided* | Companies with no jobs in Israel |
| Location: Israel only | Other countries |
| Channel: Email | WhatsApp / Telegram / SMS |
| Language: Python | Web dashboard / UI |
| Single user (me) | Multi-user accounts, subscriptions |

## 3. Functional Requirements

| ID | Requirement |
|---|---|
| FR-1 | The system shall periodically fetch the current list of job postings from each configured company. |
| FR-2 | The system shall keep only postings located in Israel. |
| FR-3 | The system shall classify postings as relevant / not relevant for a CS student role (see §5). |
| FR-4 | The system shall detect postings it has not seen before. |
| FR-5 | For each new relevant posting, the system shall send an email containing: company, title, location, posting date (if available), and a direct link. |
| FR-6 | The system shall never alert twice for the same posting. |
| FR-7 | On the first run for a company (empty history), the system shall record all existing postings as a baseline. It shall send **one summary email** listing the currently open relevant postings, not one email per posting. After that, FR-5 applies. ✅ *Decided* |
| FR-8 | The system shall notify the user if a company's fetch fails repeatedly or suddenly returns zero postings (likely a broken scraper). |
| FR-9 | Each new relevant posting shall be sent as its own email (one email per job). ✅ *Decided* |

## 4. Non-Functional Requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-1 | Latency | A new posting should trigger an alert within **15–30 minutes** of publication. ✅ *Decided* |
| NFR-2 | Politeness | At most one request burst per company per polling interval, with random jitter. Respect robots.txt and ToS where applicable. |
| NFR-3 | Cost | Running cost: **[OPEN]** $0, or a small monthly budget? |
| NFR-4 | Reliability | A failure in one company's fetcher must not stop the others. |
| NFR-5 | Extensibility | Adding a company that uses an already-supported platform should be configuration only, with no new code. |
| NFR-6 | Security | Credentials (email password / API keys) live in environment variables or a `.env` file that is git-ignored. They are never committed. |
| NFR-7 | Testability | Parsers can be tested offline against saved sample responses (fixtures). |
| NFR-9 | Scale | The system must handle **many companies** (target **[OPEN]**: e.g. 50–100+) within one 20-minute run, while staying polite to each site (NFR-2). |
| NFR-8 | Observability | Every run logs: company, number of postings fetched, number new, number alerted, errors. |

## 5. Relevance Criteria

Starting keyword list, chosen by the user. It is meant to grow over time (✅ *Decided*):
`software`, `internship`, `intern`, `student`, `hardware`, `computer science`, `data`

Matching logic (✅ *Decided*): the words are split into two groups, and a posting is relevant only if its title matches **at least one word from each group**:

- **Level group** (is this a student job?): `student`, `intern`, `internship`
- **Field group** (is it my field?): `software`, `hardware`, `computer science`, `data`, plus (added 2026-11-18, for common Israeli titles) `sw`, `hw`, `developer`, `development`, `algorithm`, `backend`, `frontend`, `fullstack`, `full stack`, `devops`, `cloud`, `verification`, `validation`. `engineer` is deliberately **not** included: it would let in mechanical and chemical engineering jobs. The live list is in `config/relevance.yaml`.

Matching rules:
- Case-insensitive.
- Whole-word matching, so `intern` does not match "**intern**al" or "**intern**ational".
- Simple plurals count (`student` matches "students").
- Exclude titles containing `senior`, `staff`, `principal`, `manager`, `director`, `lead`.

Keywords live in a config file rather than in code, so adding a word needs no code change.

## 6. Open Questions

| # | Question | My suggestion |
|---|---|---|
| Q1 | Alert latency (NFR-1)? | ✅ Decided: 15–30 min. |
| Q2 | Baseline vs. digest on first run (FR-7)? | ✅ Decided: baseline + one summary email. |
| Q3 | One email per job or a digest (FR-9)? | ✅ Decided: one email per job. |
| Q4 | How to send email? | Gmail SMTP with an App Password, or a transactional service (e.g. Resend). To be decided in an ADR. |
| Q5 | Where does it run 24/7? | To be decided in an ADR (own PC / GitHub Actions / free-tier cloud / VPS). |
| Q6 | Relevance rules (§5)? | ✅ Decided: two keyword groups (level + field). |

## 7. Glossary

- **Posting / Job**: one job advertisement, identified by `(company, external_job_id)`.
- **Fetcher / Adapter**: the component that gets postings from one site or ATS platform.
- **ATS**: Applicant Tracking System (e.g. Workday), the platform many companies use to host their careers pages.
- **Baseline**: the set of postings recorded on the first run, which are not alerted.
