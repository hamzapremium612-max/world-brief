# The Morning Brief

A daily world-and-Pakistan-affairs brief built from live RSS feeds. Every factual claim links to the article it came from. Every historical parallel is marked as interpretation and carries no source, because it does not have one.

## Architecture (GitHub Actions + Gemini API + Brevo SMTP)

Originally built across two machines when a Claude Cloud Routine (which could not reach the open internet) handled judgment and email. Migrated to run end-to-end on GitHub Actions using the Gemini API (`google-genai`) and Brevo SMTP (`smtplib`, standard library only), preserving every deterministic guard:

```text
07:17 PKT (02:17 UTC)   GITHUB ACTIONS (backup slot 08:23 PKT; skipped if already sent)
  1. fetch.py           CODE (no AI)  gather RSS feeds, enforce 24h item + feed freshness
  2. generate.py        GEMINI API    group headlines into 4-7 themes, write summaries + optional Precedent
  3. render.py          CODE (no AI)  refuse stale data, validate untrusted JSON, recover omitted stories to "Unsorted", render HTML
  4. send_email.py      CODE (stdlib) deliver via Brevo SMTP as "Hamza's AI Assistant" (Intern Rule enforced in code)
  5. commit & push                    save items.json + briefs/YYYY-MM-DD-brief.html ONLY AFTER email sends

10:00 PKT (05:00 UTC)   WATCHDOG WORKFLOW (separate workflow, stdlib only)
  watchdog.py           verifies today's brief was delivered and items.json is fresh with non-zero items
```

## Code Enforces. A Prompt Requests.

| Responsibility | Belongs to |
|---|---|
| Is this story under 24 hours old? | **code** (`fetch.py`) |
| Has a feed stopped updating? | **code** (`fetch.py`, minimum age across all entries) |
| Did the model drop or invent any story index? | **code** (`render.py`, omitted items recovered into "Unsorted") |
| Did today's brief already go out? | **code** (idempotency check in `brief.yml`) |
| Never send from personal Gmail | **code** (`send_email.py` refuses `hamzapremium612@gmail.com`) |
| Group headlines into themes & judge Precedent | **Gemini** (`generate.py`) |

## Required GitHub Repository Secrets

Set under **Settings -> Secrets and variables -> Actions**:
- `GEMINI_API_KEY` (Google AI Studio API key)
- `SMTP_USER` (Brevo SMTP login)
- `SMTP_PASS` (Brevo SMTP key)
- `SENDER_EMAIL` (`inboxahmad8@gmail.com`)
- `RECIPIENT_EMAIL` (`hamzapremium612@gmail.com`)

Optional repository variables:
- `GEMINI_MODEL` (defaults to `gemini-3.8-flash` with fallback across active Flash models)
- `SMTP_HOST` (defaults to `smtp-relay.brevo.com`)
- `SMTP_PORT` (defaults to `587`)

## Reading the Page

- **Green, sans-serif:** reported from the fetched feeds and linked.
- **Clay, serif:** historical Precedent. Interpretation, no source. Most themes carry none by design.

## Feeds

Tested live before inclusion: BBC World, Guardian World, Dawn, Tribune. (Al Jazeera and Reuters were dropped after returning zero entries.)

## Known Limits

- Headlines and feed summaries only (never fetches full article bodies).
- Capped at 12 items per feed.
- No memory between issues.
- Precedent cards are unverified interpretation by design.
- GitHub Actions `schedule` crons can drift during high load (the backup slot + idempotency check absorb dropped runs; an external `workflow_dispatch` trigger can lock an exact 8:00 AM clock if needed later).
