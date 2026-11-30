# ADR 0006: Ledger format and append-only enforcement

- Status: accepted
- Date: 2026-11-30

## Context

BUILD_PLAN.md (Phase 3) asks for an append-only ledger in which `entry_hash = sha256(prev_hash || canonical_json(payload))`, signed with a locally generated Ed25519 key. The formula leaves open whether the entry's metadata (its sequence number, type, actor, time and tenant) is covered. If it isn't, someone could relabel or reorder entries without breaking a hash.

## Decision

**One global chain.** Entries for every tenant share a single sequence (`seq` 1, 2, 3, …); `tenant_id` is a field, so filtering a tenant's entries doesn't break the chain.

**What is hashed.** The hashed "payload" is an envelope around the caller's data:

```
body       = {"seq", "tenantId", "type", "actor", "createdAt", "payloadSha256"}
entry_hash = sha256(prev_hash_ascii || canonical_json(body))
signature  = Ed25519(entry_hash_ascii)        # stored as 128 hex chars
```

`payloadSha256` is the SHA-256 of the canonical JSON of the stored payload (sorted keys, no whitespace, no floats; `provenance.canonical_json`). The first entry links to 64 zeros. Changing any field, reordering rows or renumbering them changes a hash. Recomputing the hashes without the private key leaves the signature invalid.

**Payloads carry no identities.** `run.imported` records the run ID, tool and parser versions, run time, artifact SHA-256 and outcome counts. `tenant.created` records the tenant's name, Microsoft tenant ID and domain. Check details never go into the ledger.

**The key.** `data/keys/ledger-ed25519.pem` (PKCS#8, 0600, folder 0700) is created on the first append. Its public half is written next to it. If entries exist but the key is missing, nothing is regenerated and appends fail with a message to restore `data/keys`, because a new key would make every old signature look forged. Key material is never logged, printed or exported; `SigningKey.__repr__` shows only the key ID.

**Append-only, three ways.**

1. No code path updates or deletes ledger rows.
2. ORM guards (`ledger.install_guards`): any flush that modifies or deletes a `LedgerEntry`, and any ORM bulk `UPDATE`/`DELETE` that targets it, raises `LedgerImmutable`.
3. Database triggers (migration `0002`, also attached to the model for `create_all`): SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers that abort, and a PostgreSQL trigger function that refuses `UPDATE`, `DELETE` and `TRUNCATE`.

**Concurrency.** On PostgreSQL, appends take `pg_advisory_xact_lock` so two transactions can't claim the same `seq`. SQLite serialises writers.

**Verification** (`adj ledger verify`, `GET /api/ledger/verify`) walks from entry 1 and stops at the first problem, saying exactly what it is: a missing entry (gap in `seq`), an out-of-order entry, a broken link, a changed payload, a hash mismatch, an invalid signature, or an artifact file that is missing or no longer matches its SHA-256.

## Consequences

- **Removing the newest entries can't be detected from the database alone,** because nothing after them links to them. Writs (Phase 7) record the ledger head (sequence and hash) in a signed manifest, so an exported pack proves what existed when it was made. Keeping the head hash printed by `adj ledger verify` somewhere else gives the same protection.
- **Losing `data/keys` means old entries can no longer be verified,** so back it up with the database. The README and `docs/ledger.md` say so.
- Migrations may add or remove the guards, but never touch ledger rows.
