# ADR 0008: Control statuses, ruling fingerprints and exceptions

- **Status:** Accepted
- **Date:** 2026-11-30
- **Phase:** 5

## Context

BUILD_PLAN §4 defines the control statuses and says a ruling's evidence fingerprint is "the sha256 of the sorted set of (check_ref, latest result id, outcome) + manual evidence hashes". Several cases need a decision the plan leaves open.

## Decisions

1. **The fingerprint covers outcomes, not result IDs.** Maester runs daily. If the latest result ID were part of the hash, every ruling would go stale the next morning even when nothing changed, and nobody would trust the Stale label. The plan's own example of a stale reason ("MS.AAD.3.1v1 changed from pass to fail") describes an outcome change. The hash is therefore over `(check_ref, outcome)` for every approved mapped check, plus the SHA-256 of each attached file. Result IDs and run times are still stored in `rulings.evidence_snapshot`, so the UI can say which run changed the outcome and when. Adding or removing a mapping also changes the fingerprint.
2. **Stale means any mapped check is old.** The overlay applies when *any* mapped check's latest result is older than the control's freshness window (default 7 days), not only the newest one. A control mapped to a daily Maester test and a weekly ScubaGear policy is not fresh just because one of the two ran. This is the stricter reading, and it keeps "days without a run are unknown" honest.
3. **A skipped latest result is no result.** If a check's newest result is `skipped`, the check counts as having no result, and an older pass is not reused.
4. **Manual evidence alone is Partial.** A control with attached files but no check results has evidence, but nothing tested it, so it is not Satisfied. It is not No evidence either.
5. **Statuses are computed for a point in time.** Everything (latest results, active exceptions, rulings made by then) is evaluated at `at` (default now). That makes the story's history inspectable (`?at=2026-10-02T12:00:00Z`) and prepares Phase 8's period coverage.
6. **Ledger payloads carry hashes of free text.** `ruling.recorded` stores `noteSha256`. `exception.created` stores `justificationSha256` and `ownerNameSha256`, because an owner name may be a real person's name in real use. Both entries also store the IDs, framework, control, dates, decision and fingerprint. `document.added` stores the file's title, media type, size and SHA-256. The text itself stays in the database rows, which the ledger entries point to.
7. **Manual files are identified by their bytes.** Only PDF (`%PDF-`) and PNG (signature) are accepted, up to 20 MB, whatever the file name or claimed type says. Files are stored content-addressed (`artifacts.py`), never rendered or served by the API, and the same file can't be attached twice to one control.
8. **Exceptions are validated at creation.** The expiry must be in the future and at most 365 days after the start, and the justification and owner are required. They are never edited or deleted: an expired exception stays on record and shows in the Expired list. Renewing means creating a new one. The demo seed records the story's exception as it was made on 2026-10-22, so it shows as expired today.
9. **End-to-end tests use a throwaway API.** `scripts/e2e/serve_api.py` migrates and seeds a SQLite database in a temporary folder, serves on port 8499, and deletes the folder on exit. Playwright (`@playwright/test`, pinned) starts it and `next start`. CI runs this in its own job with Chromium. Locally, `PW_CHANNEL=chrome` uses an installed Chrome.

## Consequences

- A ruling stays current through routine runs and goes stale exactly when an outcome, a mapping or a file changes, or its window ends.
- Statuses are stricter than "the newest run looks fine". The demo shows Stale during the collector outage, and anyone who stops collecting sees Stale within a week.
