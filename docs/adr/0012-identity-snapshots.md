# ADR 0012: Identity snapshots

- Status: accepted
- Date: 2026-11-30
- Phase: 9

## Context

Phase 9 adds the first Excommunicado data: identity snapshots read from Microsoft Graph. BUILD_PLAN §4 names the entities (`IdentitySnapshot`, `Principal`, `Resource`, `AccessGrant`) and says the snapshot "reuses CollectionRun". Several choices were left open:

- how close to `CollectionRun` to stay;
- what to store raw and what to store redacted;
- how to tell missing permissions apart from missing licences;
- what "privileged" means;
- how to test a Graph collector without a tenant.

## Decisions

1. **Own table, same pattern as runs.** `identity_snapshots` follows `CollectionRun`:
   - the raw snapshot is a content-addressed artifact;
   - the snapshot is unique per tenant and artifact, so storing it again is a no-op;
   - storing appends one ledger entry, `identity.snapshot`, with the artifact hash, counts and gaps.

   `graph_identity` is **not** added to the run `TOOLS`. A snapshot has no check results, so adding it would put an empty tool into every run filter, overview and writ.

2. **Raw object IDs in the database; redacted labels everywhere else.**
   - Diffs and Phase 11 remediation need the real object ID, so `identity_principals.object_id` stores it. It stays on the local machine, like the raw artifact.
   - Display names and UPNs are stored only as redacted labels.
   - The API serialises principals by token: `user-…` from the UPN (identical to the token in Maester details, so the two can be matched), and `id-…` from the object ID.
   - Group and app names stay readable: they are needed for reviews, and they are organisational rather than personal. They still pass through `redact()`, which removes any UPN, GUID or IP inside them.
   - `adj identity whois` resolves tokens from the raw artifact, in the CLI only.

3. **Two kinds of gap.**
   - `missing` means a permission was refused, or Graph failed for a section: `{section, permission, reason}`. Any entry makes the snapshot **partial**.
   - `unknowns` means the licence doesn't provide the data (`signInActivity`, `pim`), with the reason.
   - The licence is read from `subscribedSkus` first, so the collector doesn't request data it knows the tenant can't have.
   - If `subscribedSkus` itself is refused, it still asks, and Graph's error decides.
   - `User.Read.All` is the one hard requirement. Without users, a snapshot is meaningless, so collection stops with an error naming the permission.

4. **"Privileged" is a fixed list, not a heuristic.**
   - Directory roles: the 13 roles Microsoft labels "Privileged", by template ID. Exchange, SharePoint and Billing administrators are not labelled privileged by Microsoft, so they aren't here either.
   - App permissions: a short list of Graph permissions that can write to the directory, mail, files or policy.
   - Both lists live in `identity.py`, and changing them is a code change with tests.

5. **Fingerprint over raw IDs.** `grant_fingerprint = sha256(principal_oid \n resource_key \n type \n scope)`, with the principal ID lower-cased. Raw IDs, not tokens, keep fingerprints stable if a tenant's redaction salt ever changes. The fingerprint itself reveals nothing. A diff is a set difference on fingerprints.

6. **App permissions for every service principal.** `appRoleAssignments` is fetched per service principal, rather than filtering on Microsoft's own tenant ID. This costs one request per app, about 14 in the demo. In return there is no hard-coded tenant ID in the code, and third-party apps with Graph permissions are included.

7. **A defensive client.** The client:
   - sends `GET` only;
   - follows `@odata.nextLink` only to the same host (a test proves a foreign host is refused before any request is made);
   - retries 429, 503 and 504, honouring `Retry-After` up to 120 s, and gives up after 5 retries;
   - never includes the token in a `repr` or an error.

8. **Recorded fictional responses, replayed through the real collector.**
   - `scripts/fixtures/generate_identity.py` builds the Harbourline directory deterministically (UUIDv5 in a fixture namespace) and records every Graph response a collection makes, keyed by URL.
   - Tests and the demo replay the recordings through `httpx.MockTransport` and `respx`. The same `collect()` that runs against a real tenant is the one under test.
   - A test asserts that the recordings answer every request and that regenerating them is byte-identical.

9. **Sign-in: certificate or device code only.**
   - Uses MSAL `ConfidentialClientApplication` with `{private_key, thumbprint}`, or `PublicClientApplication` with a device flow.
   - The token cache is in memory and lives for one command.
   - There is no code path for client secrets; a test checks that the module has no secret or password names.

## Consequences

- Phase 10 campaigns can freeze items from a snapshot by fingerprint.
- "Unreviewed since the last campaign" and "changed since review" are set operations.
- Phase 11 verification can take a new snapshot and check that a revoked fingerprint is gone.
- Adding a privileged role or permission means editing the list in `identity.py`, which changes the snapshots computed from then on. Stored snapshots keep the flags they were stored with.
- `httpx` becomes a runtime dependency (it was dev-only), and `msal` is added. `respx` replaces `httpx` in the dev requirements.
