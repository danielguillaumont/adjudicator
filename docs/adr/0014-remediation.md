# ADR 0014: Remediation (Excommunication)

- Status: accepted
- Date: 2026-11-30
- Phase: 11

## Context

BUILD_PLAN Phase 11 asks for these:

- a reviewed PowerShell script per completed review, with `-WhatIf`;
- optional direct execution behind `ADJ_ENABLE_REMEDIATION=1`, using a separate app, a dry run and a typed tenant-domain confirmation;
- five guardrails enforced in code;
- verification by the next identity snapshot.

It left these open:

- where the raw identifiers come from;
- when a plan is made;
- what "dry run first" means precisely;
- how a script that must contain real IDs fits the redaction rules;
- how guests are handled.

## Decisions

1. **Locators sit beside the normalised snapshot, not inside it.** `identity.normalise` returns a `locators` map: fingerprint → raw IDs (role assignment ID, group ID, app role assignment ID, grant ID and scopes). Putting them in grant attributes would change every state hash and make Phase 10 reviews look stale.

   Locators are never stored in the database. Each plan re-normalises the latest raw snapshot artifact, which is already local and content-addressed. So the remediation table holds states and reasons only, never raw IDs.

2. **Plan on completion, re-plan on every use.**
   - Completing a review creates one `remediations` row per revoke decision, and appends one `remediation.planned` ledger entry.
   - Downloading a script, a dry run and execution all re-plan against the newest snapshot and settings, and ledger any change.
   - Verified, executed and failed rows keep their state.

3. **States:** planned, executed, verified, not_observed, failed and blocked. The UI uses the plan's labels: "Revoked (pending verification)" covers planned and executed, plus "Revoked (verified)", "Revocation not observed", "Blocked" with its reason, and "Failed".
   - Any snapshot taken after the reference time settles a row. The reference time is the completion, or the execution if there was one. A snapshot that no longer holds the grant gives verified; one that still holds it gives not_observed.
   - A blocked or failed row only moves when the grant disappears.

4. **Guardrails live in one pure module** (`remediation.py`) and apply to both paths.
   - **Last Global Administrator:** counts enabled people holding the role directly or through a role-assignable group. If the plan's removals together would leave none, all of them are blocked. The script and the executor also count Global Administrators live before acting.
   - **Break-glass:** the tenant's list of object IDs (ADR 0013, decision 10).
   - **Operator's own account:**
     - the script: `/me` at run time;
     - direct execution: the token's `oid` claim, which works for both app-only and delegated sign-in without another permission.
   - **Never delete:** a request allow-list (method plus path pattern, plus the body shape for PATCH and POST) checked before anything is sent. Group memberships are always removed by `/$ref`. Without it, Graph can delete the member object itself.
   - **Stop on first error:** a 404 counts as "already gone"; anything else stops the batch.

5. **Guests:** revoking a guest's group membership removes the membership. Disabling or deleting guest accounts is out of scope. A review decides on a grant, not an account, and deleting needs permissions (`User.ReadWrite.All`) this tool should never hold.

6. **The script is an explicit opt-in to raw IDs.**
   - It can't run without real object IDs. The web download needs a ticked acknowledgement, and the API needs `includeRawIds: true`.
   - The response is `Cache-Control: no-store`. The script is never stored, and only its SHA-256 is ledgered.
   - This is the one API response with raw identifiers, which CLAUDE.md allows for exports with explicit opt-in.
   - The file has a UTF-8 BOM, so Windows PowerShell 5.1 reads it correctly.

7. **Direct execution is CLI only.** It needs:
   - `ADJ_ENABLE_REMEDIATION=1`;
   - a separate client ID (the reader's is refused);
   - a dry run of the **same plan hash** within 24 hours, ledgered;
   - `--confirm-domain` equal to the tenant's primary domain.

   There is no HTTP endpoint that writes to a tenant, so a browser page, the MCP server, webhooks and the ingest API can't reach it.

8. **Permissions are checked from the token.** The dry run reads `roles` (app-only) or `scp` (delegated) and names any missing permission before anything is sent. The token is read, not verified; Graph verifies it.

9. **Tests never touch Graph.**
   - Direct execution runs against `httpx.MockTransport`.
   - The script runs in a real PowerShell, with the Graph cmdlets replaced by local functions.
   - A golden file pins the script's text.

10. **The demo shows both outcomes.** The demo reviewers also revoke the referrals guest who leaves on day 75, so the day-88 snapshot verifies one revocation and shows seven as not observed. The demo ledger grows from 176 to 185 entries.

## Consequences

- Phase 12's "new privileged grant" alert and the v1.1 demo GIF can end on a verified revocation.
- Re-planning reads the raw snapshot each time, which costs a second or so for a large tenant. That's acceptable for an explicit action.
- If Microsoft changes an assignment's ID between snapshots, the next plan uses the new one. A dry run made before that no longer matches the plan, so it must be run again.
