# The Ledger (evidence history)

Every import is recorded in the Ledger, and from later phases so is every uploaded document, mapping decision, Ruling (attestation) and Exception. Entries are never edited or removed. Each one is hash-linked to the entry before it and signed with a key that exists only on this machine, so any change to history is detectable. The format is in `docs/adr/0006-ledger-format.md`.

## Verify it

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj ledger verify
```

```bash
# bash, from apps/api (or: docker compose exec api adj ledger verify)
.venv/bin/adj ledger verify
```

On success it prints the number of entries, confirms that the chain and every signature are intact and every stored file still matches its hash, and prints the head (the last entry's number and hash). On failure it exits with code 1 and names the first broken entry and what is wrong, for example `Entry 42: the payload was changed after it was recorded.` Use `--skip-artifacts` for a faster check that doesn't re-hash stored files.

The **Ledger** screen runs the same check when it opens, and marks each entry it lists as verified.

## Back up the key with the database

The signing key is `data/keys/ledger-ed25519.pem`. It is created the first time something is recorded, readable only by you, and never logged, committed or exported; evidence packs include only the public key. **If the key is lost, old entries can no longer be verified,** and Adjudicator refuses to create a new key while entries exist. Back up `data/keys/` together with the database. In Docker both live in the `adjudicator_data` and `adjudicator_pg` volumes.

## Checkpoints and proofs (since v3)

A **checkpoint** is a signed Merkle tree head: a ledger entry (**Checkpoint (Merkle tree head)**) holding the number of entries it covers and the RFC 9162 root over them. With it you can prove **one** entry without handing over the rest of the ledger, and prove that a later checkpoint extends an earlier one without changing anything.

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj ledger checkpoint      # covers every entry so far (no-op if nothing is new)
.\.venv\Scripts\adj ledger proof 42        # an inclusion proof for entry 42, as JSON
```

```bash
.venv/bin/adj ledger checkpoint
.venv/bin/adj ledger proof 42
```

Or use **Create checkpoint** on the Ledger screen, `POST /api/ledger/checkpoints`, `GET /api/ledger/entries/{seq}/proof` and `GET /api/ledger/checkpoints/consistency?from=&to=`. `adj ledger verify` recomputes every checkpoint's root, so a checkpoint over a different history fails verification even when it's validly signed. The demo seed ends with a checkpoint. Details: [ADR 0023](adr/0023-ledger-checkpoints.md).

## What it can't prove on its own

Someone with write access to the database could delete the newest entries, because nothing after them links to them. Keep the head printed by `adj ledger verify` somewhere else, or export a [writ](writs.md) (evidence pack). It carries the chain up to the head in a signed manifest, and the export itself is recorded as a **Writ exported** entry.

## Share the key ID, not the key

`adj ledger key` prints the public key and its 16-character key ID. Give auditors the ID through a channel other than the writ itself, so `verify.py --key-id` can prove a writ was signed by your ledger.
