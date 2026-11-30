# ADR 0015: Continuous collection, owner login and alerts

- Status: accepted
- Date: 2026-11-30
- Phase: 12

## Context

Phase 12 adds three things:

- a collector script with ingest tokens;
- an optional owner login for when the API is reachable by collectors;
- alerts to webhooks and Microsoft Teams.

Until now, everything has assumed a single person on `127.0.0.1` with no accounts. This ADR records how the new parts fit that model without weakening it.

## Decisions

1. **Login is off by default and explicit when on.**
   - `ADJ_REQUIRE_LOGIN=1` installs a middleware that requires the owner's session on every `/api` route except health, version, sign-in and ingest.
   - `adj serve` refuses a non-loopback `--host` unless login is on. The container passes `--published-on-loopback`, because Compose publishes its port on `127.0.0.1` only.
   - The owner is created on the server with `adj owner set-password`, never through the browser. So nobody can claim an exposed instance first.

2. **One owner, Argon2id, server-side sessions.**
   - Passwords and ingest-token secrets use argon2-cffi's defaults (Argon2id, RFC 9106 low-memory profile).
   - The session cookie is 256 random bits. Only its SHA-256 is stored.
   - Cookies are `HttpOnly`, `Secure` and `SameSite=Strict`. Browsers accept `Secure` on `http://127.0.0.1` and `http://localhost`. `ADJ_COOKIE_SECURE=0` exists for unusual setups and is discouraged.
   - Sessions end after 12 hours, or after 2 hours idle. Changing the password ends every session.
   - **Session fixation:** sign-in always issues a new random ID and revokes the one the browser had, so a planted ID is never used.

3. **CSRF: two independent checks on writes.**
   - The existing `X-Adjudicator-Client` header (ADR 0005) forces a CORS preflight, which the API refuses for other origins.
   - With login on, writes also need `X-CSRF-Token` to equal the session's token. The token is a non-HttpOnly cookie that the page echoes back (double submit, compared in constant time on the server).

4. **Rate-limited sign-in.**
   - At most 5 failures per client address and 50 overall in 15 minutes, then `429` with `Retry-After`.
   - The limit lives in memory, so a restart clears it. That's acceptable for a single process.
   - A wrong username costs the same Argon2 verification as a wrong password, so timing doesn't reveal which was wrong.

5. **Ingest tokens can only upload.**
   - Format: `adj_ingest_<12 hex lookup>_<43 chars>`. The lookup finds the row, so an unknown token costs at most one Argon2 verification.
   - Scope `runs:write`, one tenant, shown once, revocable. Creating and revoking are ledgered, and imported runs name the token in their ledger actor.
   - A middleware refuses any request that carries an ingest token on any path except `POST /api/ingest/runs`, so a token can't read anything, with or without login on. The ingest answer holds only the run ID and a message.
   - A file from another tenant is refused by the existing tenant check.

6. **The collector.**
   - `collectors/Invoke-AdjudicatorCollection.ps1` runs `Invoke-Maester -OutputJsonFile … -NonInteractive` and/or `Invoke-SCuBA -OutPath … -Quiet` (parameters as documented by each project on 2026-11-30), then uploads.
   - The upload uses `System.Net.Http` multipart, so it is the same code in Windows PowerShell 5.1 and PowerShell 7. Redirects are not followed.
   - The token comes from a DPAPI-protected `Export-Clixml` file or `ADJ_INGEST_TOKEN`, and is never printed.
   - HTTPS is required except to loopback.
   - Tests:
     - Pester 5.7.1 with mocked tools;
     - a pytest that runs the real script against a live local API.
   - Pester is downloaded once and checked against a pinned SHA-256, because Windows PowerShell's built-in PowerShellGet can't bootstrap NuGet non-interactively.

7. **Alerts are computed, not stored as events.**
   - Each alert is derived from current state:
     - privileged grants that appeared after the last review covering them;
     - regressions in the last 7 days;
     - stale rulings;
     - overdue reviews;
     - app credentials expiring within 30 days.
   - Each alert has a stable key, and `alert_sent` records which keys each channel has had, so every alert is delivered once.
   - Each dispatch sends one digest per channel (up to 20 listed), which stays well inside Teams' rate limit.
   - A failed delivery marks nothing, so the next dispatch retries.
   - Dispatch runs after each import and identity snapshot. The time-based kinds also need `adj alerts run`, scheduled daily.

8. **Webhook URLs are secrets.**
   - Teams Workflows URLs carry a signature. The URL is stored in the database but never returned by the API (only `scheme://host/…`), never ledgered (channel ID, name, kind and host only) and never logged. Error messages name the exception type, not its text.
   - HTTPS is required except to loopback, and redirects are not followed.
   - Payloads carry redacted data only.

9. **Teams means Workflows.** Office 365 connectors in Teams were retired in May 2026 (Microsoft Learn). Channels of type `teams` post an Adaptive Card (version 1.2) in the `{"type":"message","attachments":[…]}` envelope that Workflows webhooks accept.

10. **"Dry run" and "send test"** are two features:
    - the Alerts screen lists every current alert, and which channels would get it, without sending anything;
    - **Send test** posts a message clearly marked as a test and marks nothing as sent.

## Consequences

- Single process only: the login throttle and the per-request session lookup assume one API process. Multi-user accounts remain out of scope.
- Alert channels and ingest tokens are per tenant, like everything else.
- Changes to channels and tokens are in the ledger. Individual deliveries are recorded in `alert_deliveries`, not the ledger, because they're notifications, not evidence.
