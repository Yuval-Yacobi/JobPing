# ADR-003: How JobPing Sends Email

- **Status:** Accepted
- **Date:** 2026-11-18
- **Related:** [requirements.md](../requirements.md) (FR-5, FR-7, FR-8, NFR-3, NFR-6), [data-model.md](../data-model.md) (`alerts` table), [ADR-004](004-hosting.md)

## Context

JobPing sends three kinds of email (data model, D6):
- **job:** one new relevant job (FR-5)
- **summary:** the first-run list of open relevant jobs (FR-7)
- **health:** a site seems broken (FR-8)

Requirements: **$0** (NFR-3), secrets never in git (NFR-6), **one recipient** (the user). Volume is low: a few emails a day at most.

## Options Considered

| # | Option | Pros | Cons |
|---|---|---|---|
| 1 | **Gmail SMTP with an App Password** | Free. Python's built-in `smtplib`, nothing to install. Simple, and enough for sending to ourselves. | The account's App Password is a secret to protect. Gmail has daily sending limits (far above our needs). A new account's emails may land in spam at first. |
| 2 | **Email-sending service** (e.g. Resend, SendGrid) | Built for programs. Delivery stats. Scales to many recipients. | Sign-up and an API key. An extra library. Its features (many recipients, custom domains) aren't needed for one recipient. |
| 3 | **Personal Gmail account** (same method as 1) | No new account | If the App Password leaks, the user's personal account is exposed. Alerts mix with personal sent mail. |

## Decision

**Option 1: Gmail SMTP with an App Password, from a new Gmail account used only by JobPing.** It sends to the user's real inbox.

```
JobPing ──(SMTP, encrypted)──► smtp.gmail.com ──► user's real inbox
         logs in as the JobPing Gmail account
         using an App Password
```

### Why a separate account
- **Damage control:** if the App Password ever leaks, only the JobPing account is affected, not the user's personal email.
- **Clean separation:** the JobPing account's "Sent" folder is a natural log of every alert.

### Connection details
- Server `smtp.gmail.com`, port **587** with **STARTTLS** (the connection is upgraded to encrypted before logging in).
- Authentication with a **16-character App Password**. This requires **2-Step Verification** on the JobPing account. The account's real password is never used by JobPing.

### Secrets and configuration (NFR-6)

All secrets live in a **`.env`** file on the user's PC. `.env` is listed in **`.gitignore`**, so git never uploads it.

```
# .env  (never committed)
SMTP_USER=<the JobPing gmail address>
SMTP_APP_PASSWORD=<16-character app password>
ALERT_TO=<the user's real email address>
```

The repo includes a **`.env.example`** with the same names and no real values, so anyone cloning the project knows what to fill in.

### Fits the data model
- The notifier sends every `alerts` row with `status = 'pending'`. On success it sets `sent`. On failure it increases `attempts`, and the alert is retried next run (at-least-once delivery, data model §4).
- **The notifier sits behind a `Notifier` interface**, so adding WhatsApp or Telegram later means writing a new notifier class. Nothing else changes (same idea as the fetchers in ADR-001).

## Consequences

**Positive**
- $0, nothing to install, and nothing beyond a Gmail account to sign up for.
- Leaked credentials can't reach the user's personal account.
- New channels can be added later through the `Notifier` interface.

**Negative / Risks**
- **Spam folder:** a new account's first emails may be marked as spam. Mitigation: mark the first one "Not spam" and add a Gmail filter on the receiving side ("never send to spam").
- **Google can change its rules** for App Passwords. Mitigation: the `Notifier` interface makes it easy to switch to option 2.
- **Gmail sending limits:** far above our volume (a few emails a day), so not a real risk.
- **One more account to look after.** It needs 2-Step Verification to stay enabled.

## Resolved Questions

| # | Question | Decision | Why |
|---|---|---|---|
| Q-A | Email format | **Plain text** for v1 | Easiest to build and test, readable everywhere. HTML can come later. |
| Q-B | Subject line format | `[JobPing] NVIDIA: Software Student (Yokneam)` | Company, title and city are visible in the inbox list without opening the email. The `[JobPing]` prefix makes a Gmail filter easy. |
