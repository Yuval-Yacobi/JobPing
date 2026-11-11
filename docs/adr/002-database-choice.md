# ADR-002: Database Choice

- **Status:** Accepted
- **Date:** 2026-11-11
- **Related:** [data-model.md](../data-model.md), [ADR-001](001-data-fetching-strategy.md), ADR-004 (hosting, not written yet)

## Context

The [data model](../data-model.md) defines what JobPing stores. The database must support:

| Need (from the data model) | Why |
|---|---|
| Fixed, well-defined tables (`jobs`, `alerts`, `runs`) | The data is structured and relational, with a foreign key `alerts.job_id → jobs.id` |
| **Uniqueness constraints** (`UNIQUE(company, external_id)`, one job alert per job) | The database itself guarantees FR-6 (never alert twice) |
| **Transactions** | Saving a job and its pending alert together (at-least-once delivery) |
| Small scale | A few thousand rows, growing slowly. **One writer** (the JobPing process) |
| Low cost | NFR-3. Ideally $0 |
| Simple to run | A one-person student project; less infrastructure means fewer things to break |

## Options Considered

| # | Option | Pros | Cons |
|---|---|---|---|
| 1 | **SQLite** | No server: the whole database is **one file**. Built into Python (`import sqlite3`). Full SQL, transactions, unique indexes, foreign keys, partial indexes. Zero cost. Easy to inspect, back up and reset. | Only one writer at a time (fine for us). Weak typing (no real timestamp or boolean type). Needs a **persistent disk** where it runs. Foreign keys are **off by default** and must be switched on. |
| 2 | **PostgreSQL** | Industry standard, a strong resume signal. Real types (`TIMESTAMPTZ`, `BOOLEAN`). Handles many concurrent users. Runs anywhere, including managed cloud services. | A server to install, run and secure, or a managed cloud service to sign up for. A network dependency: if it's down, JobPing is down. Far more than v1 needs. |
| 3 | **MongoDB** (document DB) | Flexible schema; JSON-like documents look like the raw API responses. A popular name. | Our data is **relational**, and MongoDB has no foreign keys. Multi-document transactions need a special setup. We would be fighting the tool to get guarantees SQL gives for free. Choosing it "for the name" is hard to defend in an interview. |
| 4 | **JSON file** (no database) | Simplest possible start | No constraints, no transactions, no queries. A crash mid-write can corrupt the file. We would be reinventing a database, badly. |

## Decision

**SQLite for v1**, accessed through a **repository layer** so the rest of the code never talks to the database directly.

### Why SQLite
- It gives us **every guarantee the data model needs** (constraints and transactions) at zero cost and with zero infrastructure.
- Our workload (one writer, a few thousand rows) is the case SQLite was designed for.
- **Choosing the simplest tool that meets the requirements** is itself an engineering skill, and an easy one to explain in an interview: "PostgreSQL solves problems I don't have yet."

### The repository layer: keeping the door open to PostgreSQL

```
 Fetchers / relevance / notifier
              │   save_job(), get_pending_alerts(), record_run() ...
              ▼
      ┌──────────────────┐
      │   Repository     │   ← the only code that knows SQL
      └────────┬─────────┘
               ▼
            SQLite  (could be swapped for PostgreSQL later)
```

If we ever move to PostgreSQL (multiple users, a web dashboard, or hosting without a persistent disk), **only the repository changes**.

### SQLite specifics we must handle

| Gotcha | How we handle it |
|---|---|
| Foreign keys are **disabled by default** | Run `PRAGMA foreign_keys = ON;` on every connection |
| No native timestamp type | Store **ISO-8601 UTC text** (`2026-11-11T09:15:00Z`). It sorts correctly as text |
| No native boolean | Store `0` / `1` |
| "One job alert per job" with nullable `job_id` | A **partial unique index**: `CREATE UNIQUE INDEX ... ON alerts(job_id) WHERE kind = 'job'` |
| Concurrent writers | Not an issue: JobPing is a single process |

## Consequences

**Positive**
- Nothing to install or pay for. `git clone` + run = working system.
- Tests can use a **fresh temporary database per test** (or an in-memory one: `sqlite3.connect(":memory:")`), so tests are fast and isolated (NFR-7).
- The database is one file, easy to inspect with tools such as *DB Browser for SQLite*, and easy to back up.

**Negative / Risks**
- **SQLite needs a persistent disk.** If ADR-004 picks hosting where the disk is wiped after every run (e.g. some free CI runners), the database file would be lost each time. Mitigation: ADR-004 must take this into account. If needed, we switch to a managed PostgreSQL, a change contained in the repository layer.
- Less of a resume buzzword than PostgreSQL. Mitigation: we can explain the reasoning, and SQL skills carry over directly.
- Weak typing means the database won't catch every wrong value. Mitigation: `CHECK` constraints for status and kind values, and validation in the code.

## Migration Path (if we outgrow SQLite)

**Triggers to switch to PostgreSQL:**
- ADR-004 hosting has no persistent disk
- A web dashboard reads the database while JobPing writes to it
- JobPing gets multiple users

**What switching involves** (estimated: an afternoon to a day):
1. Translate `schema.sql` to PostgreSQL types (`TEXT` timestamps → `TIMESTAMPTZ`, `0/1` → `BOOLEAN`, auto-increment → `GENERATED ... AS IDENTITY`).
2. Update the repository's connection code and any dialect-specific SQL.
3. Run the same repository tests against PostgreSQL. Passing tests confirm the switch.
4. A one-off script copies existing rows from SQLite to PostgreSQL.

**What keeps it cheap:** the repository layer (only one module knows SQL), using standard SQL, and keeping SQLite-specific features inside the repository.

Switching to a non-SQL database (e.g. MongoDB) would be far costlier, since the data model and every query would need redesign. Starting with SQL keeps both SQL options open.

## Resolved Questions

| # | Question | Decision | Why |
|---|---|---|---|
| Q-A | How does Python code talk to the database? | Plain `sqlite3` with **hand-written SQL**, behind the repository | Every query is visible and explainable. With 3 tables, an ORM (SQLAlchemy) adds more to learn than it saves. |
| Q-B | How is the schema created and changed? | One **`schema.sql`** file + a version number in the database (`PRAGMA user_version`) | Simple and transparent for v1. Revisit (e.g. Alembic) if the schema starts changing often. |
| Q-C | Does this choice depend on hosting? | **Yes.** ADR-004 must provide a persistent disk, or trigger the PostgreSQL migration | Avoids paying PostgreSQL's complexity up front. The migration path above keeps that option cheap. |
