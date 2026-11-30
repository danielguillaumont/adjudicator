# ADR 0013: Access review campaigns

- Status: accepted
- Date: 2026-11-30
- Phase: 10

## Context

Phase 10 turns identity snapshots into access reviews. BUILD_PLAN §5 fixes the main points:

- items frozen from the latest snapshot;
- keep, revoke or needs-info decisions, with justification rules;
- deterministic recommendations;
- offline sheets checked with a per-campaign HMAC;
- unreviewed and stale grants;
- evidence for PR.AA-05, CC6.2, CC6.3, A.5.15 and A.5.18.

It left these open:

- how items are grouped and reviewers assigned;
- what "changed" means for staleness;
- where the sheet key comes from;
- how decisions are ledgered;
- what a completed review produces.

## Decisions

1. **Items are copies, not references.** Each item stores the grant fingerprint, a state hash, and the principal and resource labels and facts (enabled, sign-in, owners, credential expiry) as they were in the snapshot. Its recommendations are frozen too. Later snapshots or settings don't change what a reviewer saw.

2. **Item groups, first match wins.** Every grant sorts into one group, checked in this order:

   1. privileged roles;
   2. other roles;
   3. app permissions;
   4. guests;
   5. groups.

   The first group that applies and is in scope wins. A guest's group membership is reviewed as a guest when guests are in scope, otherwise as a group membership of a chosen group. Each group has one reviewer label (default: IT lead, Practice manager, App owner, Group owner). A label is a name, not an account.

3. **Staleness by state hash.** `state_hash` is the SHA-256 of the grant's account kind, whether the account is enabled, whether the access is privileged, and the grant's own attributes. Sign-in time is left out, because the decision was about the access, not the activity.

   Coverage for a grant uses the newest completed review whose **scope** covers it:
   - in that review with the same hash: **current**;
   - in it with a different hash: **stale**;
   - not in it: **unreviewed**, "appeared after".

   A grant that no completed review covers is **unreviewed** too. It is counted separately ("never in a review's scope"), so the headline ("N privileged grants unreviewed since the … review") only counts what is new since a review that should have caught it.

4. **Campaign status: open or completed is stored; overdue is computed** from the due date at read time, so it can't drift.

5. **Sheet HMAC key: derived, never stored per campaign.**
   - A 32-byte local secret, `data/keys/review-sheets.key` (0600), is created on first use, like the signing key, and never exported.
   - The per-campaign key is `HMAC(secret, "adjudicator.review-sheet.v1:" + campaign id)`. The campaign stores only `hmac_key_ref = "review-sheets.key/v1"`, so rotating to v2 later doesn't break old campaigns silently.
   - Each row's check is an HMAC over item ID, reviewer, principal token, access and assignment type, truncated to 32 hex characters (128 bits).
   - A row from another campaign fails because the key differs.

6. **Sheets are written by hand, read with defusedxml.**
   - The XLSX writer emits a minimal workbook: inline strings, a frozen header, a data-validation dropdown, and a "How to fill in" sheet. This avoids a spreadsheet library dependency.
   - The reader accepts what Excel or LibreOffice save back: shared strings, rich text and inline strings. It parses with `defusedxml` with DTDs forbidden, and caps size, member count, total uncompressed size, compression ratio and rows.
   - CSV is UTF-8 with a BOM, and formula-looking cells are prefixed with `'`.
   - `defusedxml==0.7.1` is the only new runtime dependency.

7. **Import is all or nothing.** One bad row refuses the whole file, and the message lists every problem by row number. A partially applied sheet would leave the reviewer unsure what was recorded.

8. **One ledger entry per decision, always.**
   - `review.decided` carries the item, principal token, resource, decision, a SHA-256 of the justification, who, how (app or sheet) and whether it was part of a bulk decision.
   - Repeating the current decision with the same justification is a no-op, with no entry.
   - The justification text lives in the item and the completion report, not the ledger. Free text stays out of every writ's `ledger.json`, and the hash still pins it.

9. **Completion produces evidence, not a status.**
   - Completing writes a JSON report (`adjudicator.access-review.v1`, redacted tokens only) as a content-addressed artifact and appends `campaign.completed`.
   - It adds one `access_review` evidence item, with its own `document.added` entry, to each of NIST PR.AA-05, SOC 2 CC6.2 and CC6.3, and ISO 5.15 and 5.18. These are IDs only for the licensed frameworks.
   - The evidence kind is new (`access_review`) so dockets and writs can label it. It counts as manual evidence, so on its own a control is **Partial**, as with any document. Nothing was tested automatically.

10. **Settings per tenant, chosen by token.** Partner domains, break-glass accounts and the Global Administrator limit live in `access_settings`.
    - Break-glass accounts are picked from the latest snapshot by `id-…` token and stored as object IDs. Phase 11 remediation needs the real ID to refuse to touch them.
    - The API offers the current Global Administrator holders as choices, so the owner never types an ID.

11. **Rules never assume.** `guest_inactive` needs a known sign-in. `standing_admin` needs the snapshot to show PIM is available (P2). `guest_unrecognised_domain` needs partner domains to be set. Otherwise the rule stays silent rather than guessing.

## Consequences

- A review records what reviewers decided. It doesn't change the tenant. Phase 11 adds remediation scripts for revoke decisions, and verifies them against later snapshots.
- The fictional demo seeds one completed review, "Autumn access review", on the day-45 snapshot. Its guest decisions go through a real CSV export and import. The Global Administrator added on day 70 shows as unreviewed, and the receptionist disabled on day 80 shows as stale.
- The demo ledger has 176 entries; the CI compose check expects that.
