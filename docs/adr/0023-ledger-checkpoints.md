# ADR 0023: Ledger checkpoints and Merkle proofs

- Status: accepted
- Date: 2026-12-13

## Context

The ledger is a hash chain: verifying any entry means walking from entry 1 to it, and handing an auditor the evidence for one control means handing over every tenant's history (v3 plan, W2). A year for three tenants is 3,289 entries (`docs/benchmarks.md`). Certificate Transparency solved the same problem with Merkle trees: a signed tree head lets anyone prove one leaf is included, and that a later head extends an earlier one, with a logarithmic number of hashes (RFC 9162 §2.1, checked 2026-12-13).

## Decision

- **Tree:** RFC 9162 §2.1 exactly, with SHA-256. Leaves are the ledger entries' `entry_hash` values in sequence order: leaf = `SHA-256(0x00 || entry_hash)`, node = `SHA-256(0x01 || left || right)`, split at the largest power of two below the size. Inclusion (`PATH`) and consistency (`PROOF`/`SUBPROOF`) proofs and their verification algorithms follow §2.1.3 and §2.1.4 step by step (`adjudicator/merkle.py`, pure, no dependencies).
- **Checkpoint = ledger entry.** A checkpoint is an ordinary entry, `ledger.checkpoint`, with payload `{treeSize, rootHash, algorithm}` covering entries 1 to `treeSize` (everything before it). It is hash-chained and signed like every entry, so it needs no separate signature format. Creating one when nothing was added since the last checkpoint returns the last one instead of adding another.
- **Verification:** `verify_entries` recomputes each checkpoint's root while walking the chain. A checkpoint whose root doesn't match fails, even with a valid signature (an operator holding the key can't sign a different history into a checkpoint without verification noticing).
- **When checkpoints are made:** on demand (`adj ledger checkpoint`, `POST /api/ledger/checkpoints`, the Ledger screen), at the end of `adj demo seed`, and, from M3, automatically when a writ is exported. The plan said "after each import batch, at most once a minute"; that would add an entry per import to every ledger and to every count users see, for little gain, because what needs a checkpoint is an export to someone else. Recorded here as a deviation.
- **API:** `GET /api/ledger/checkpoints`, `POST /api/ledger/checkpoints`, `GET /api/ledger/entries/{seq}/proof?checkpoint=`, `GET /api/ledger/checkpoints/consistency?from=&to=`. The CLI prints a proof only after checking it.

## Consequences

- A writ (M3) can carry, per included entry, its inclusion path against one checkpoint, and only the selected tenant's entries.
- The tree size is authenticated by the checkpoint, not by the proof: an inclusion path can verify for more than one tree size against the same root (inherent in RFC 9162), so verifiers must take size and root together from the signed checkpoint.
- Checkpoints themselves are not timestamped by anyone independent yet: M2 adds opt-in RFC 3161 tokens on checkpoint roots.
