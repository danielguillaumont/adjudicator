# ADR 0025: Writs prove their entries with Merkle proofs (format adjudicator-writ/2)

- Status: accepted
- Date: 2026-12-13
- Amends: ADR 0010 (writ format), ADR 0024 (when timestamps are requested)

## Context

v3 plan, W2 and M3. A `adjudicator-writ/1` writ carried the whole ledger chain from entry 1, with other tenants' entries "sealed" (sequence number, hashes and signature). That leaks how much the other tenants did and when, grows with the whole ledger, and asks the auditor to trust that the head the manifest names is real. Checkpoints (ADR 0023) and timestamps (ADR 0024) make a better shape possible, and auditors without Python had no way to check a writ at all.

## Decision

- **Format `adjudicator-writ/2`.** `export_writ` first makes a checkpoint of every entry so far (or reuses the current one), then:
  - `ledger/entries.jsonl` holds only this tenant's entries and tenant-less ones, each with `proof`: the RFC 9162 §2.1.3 inclusion path (hex) to the checkpoint's root. Other tenants' entries are not in the writ; the manifest records how many were left out.
  - `ledger/checkpoint.json` holds the checkpoint entry and, if it was timestamped, the `ledger.timestamped` entry; `ledger/timestamp.tst` holds the RFC 3161 token.
  - The manifest's `ledger` section names the checkpoint (`checkpointSeq`, `checkpointHash`, `treeSize`, `rootHash`), the counts and whether it's timestamped. The `writ.exported` entry records `checkpointSeq`.
- **Timestamps at export.** If `ADJ_TSA_URL` is set, export also asks the TSA for a token on the writ's checkpoint (the same 32-byte hash as ADR 0024; still opt-in by configuration). A TSA that's down doesn't stop the export: the writ goes out without a timestamp and says so.
- **The unsigned preview** (`GET /api/writs/summary`) still writes nothing: it uses the current checkpoint if there is one, otherwise an unsigned tree over every entry.
- **verify.py** verifies `/1` and `/2`. For `/2` it checks the checkpoint entry (signature, hashes, type, that it's the one the manifest names), every entry (signature, payload hash, entry hash, tenant, and the inclusion proof, with its own copy of the RFC 9162 algorithm since it may import only the standard library and `cryptography`), links between consecutive entries, and that the timestamp token's message imprint is the checkpoint hash (a minimal DER walk). It does not check the TSA's CMS signature; the README gives the `openssl ts -verify -token_in` command, which was run against the demo TSA's tokens. It now splits `entries.jsonl` on `\n` only: `splitlines()` also split on U+2028, U+2029 and U+0085, which canonical JSON leaves raw inside strings.
- **verify.html** is the same verifier in one self-contained page: a zip reader (DecompressionStream `deflate-raw`, CRC-32 checked), Web Crypto Ed25519 and SHA-256, and a JSON parser that keeps number lexemes so canonical bytes match Python's `json.dumps` (code-point key order, Python float formatting). Its CSP has no `'unsafe-inline'`: `scripts/writ/pin_verify_html_csp.py` pins the script and style hashes, and a test fails if they drift. It goes in every writ and on the site at `/verify/`.
- **They must agree.** `tests/test_writ_proofs.py` runs the page's script under Node against good, re-signed, timestamped and eleven kinds of tampered writs plus the v1 sample, with the right, no and a wrong key ID, and requires identical result, message and notes. The site's Playwright suite (`site-e2e/verify.spec.ts`) does the same in Chromium against the published sample writ and tampered copies, with axe.

## Consequences

- Writs no longer reveal other tenants' activity, only a count.
- Each writ adds a checkpoint entry to the ledger (none if one is current). Checkpoints are cheap and harmless.
- `/1` writs remain verifiable forever; `fixtures/contract/writ/v1/sample-writ-v1.zip` keeps that tested.
- The browser verifier depends on Ed25519 in Web Crypto (Chrome/Edge 137+, Firefox 130+, Safari 17+); older browsers get a plain message pointing to `verify.py`.

## Sources (checked 2026-12-13)

- RFC 9162 §2.1.3 (inclusion proofs and their verification).
- RFC 3161 §2.4.2 (TSTInfo, messageImprint); RFC 5652 (CMS SignedData).
- MDN: `DecompressionStream` (`deflate-raw`), `SubtleCrypto.verify` with Ed25519 (browser support tables).
- OpenSSL 3.0 `openssl-ts(1)`: `-verify -token_in -digest -CAfile`.
