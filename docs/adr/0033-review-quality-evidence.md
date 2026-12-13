# ADR 0033: Review-quality evidence

- Status: accepted
- Date: 2026-12-13

## Context

v4 plan, W5 and M5. A completed access review proved *that* every item had a decision, not *how* the decisions were made. A review where one person kept 600 items in four minutes looks the same in the report as a careful one, and auditors increasingly ask for evidence that reviews were meaningful. Repeated "keep" by the same person, review after review, is a second sign worth showing.

## Decision

- **From the ledger.** Every `review.decided` entry already records who, which item, the decision, whether it came from the app or a sheet, and whether it was a bulk action. Entries now also carry `decidedAt`. Pure module `review_quality.py` reads these, so it can't be edited after the fact without breaking the ledger.
- **Per reviewer:** decisions, items, kept, revoked, needs info, bulk and sheet counts, and the median gap between one-at-a-time decisions in the app (sheet imports and bulk actions have no meaningful pace, so they're excluded).
- **Named flags** (thresholds in `docs/review-quality.md`): `all_kept` (20+ items, none revoked), `fast` (median gap under 5 seconds over 20+ single decisions), `mostly_bulk` (80 % or more in bulk), `high_risk_kept_in_bulk` (any High-risk item kept in a bulk action). **Possible rubber stamp** = `all_kept` and (`fast` or `mostly_bulk`), with the flags shown.
- **Keep streaks:** a grant kept by the same reviewer in three or more completed reviews running is noted on the item.
- **Never a consequence.** Nothing changes a decision or blocks completion. The screen says "evidence of how decisions were made, never a penalty"; what to do about it is the owner's call.
- **Evidence:** the completed-review report becomes `adjudicator.access-review.v2`, adding each item's risk level and the quality summary (reviewer names redacted). It's stored as an artifact and included in writs with the review; the writ summary lists each review in the period with its flags.
- **Delegation and reminders**, both ledgered: undecided items can be handed to another reviewer (`campaign.delegated`; decided items can't), and a reminder can be recorded (`campaign.reminded`, who has how many items left). Adjudicator doesn't send reminders: the owner passes them on. No email or chat permission is needed.

## Consequences

- Reports from before v4 have no `quality`; the writ summary says so for them.
- Thresholds are fixed and documented rather than tuned per tenant, so two tenants' evidence means the same thing.
- Reviewers' pace is recorded as evidence about the process; it's shown to the owner and auditors only, never ranked across people.
