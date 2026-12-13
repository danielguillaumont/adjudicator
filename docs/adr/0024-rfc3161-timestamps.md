# ADR 0024: Opt-in RFC 3161 timestamps on checkpoints

- Status: accepted
- Date: 2026-12-13

## Context

v3 plan, W1: ledger entries are signed by a local key, so time is self-attested. RFC 3161 Time Stamping Authorities issue signed tokens binding a hash to a time; they're widely available (FreeTSA, DigiCert, Sectigo and others publish RFC 3161 endpoints; checked 2026-12-13) and verifiable offline. CLAUDE.md requires data leaving the machine to be opt-in, documented and limited to hashes for timestamping.

## Decision

- **What is timestamped:** a checkpoint's `entry_hash` (ADR 0023) is the message imprint, as is (it is already a SHA-256 over the checkpoint entry, which commits to the tree size, the Merkle root and the chain). The request is a DER TimeStampReq with SHA-256, a 63-bit random nonce and `certReq = true`. Nothing else is sent.
- **Opt-in:** `ADJ_TSA_URL` (empty by default) and `ADJ_TSA_ROOTS` (a PEM file of trusted roots). Triggered only by `adj ledger timestamp`, `POST /api/ledger/timestamps` or the Ledger screen's **Get a timestamp**, which appears only when a TSA is set, and (since ADR 0025) by exporting a writ while a TSA is set. Failures never block imports, exports or anything else.
- **No new dependency:** a small DER reader/writer (`der.py`, standard library, bounded, DER only) and the existing `cryptography` package for certificates and signatures. Verification (`timestamps.verify_token`) checks the response status; the CMS SignedData with one signer and an id-ct-TSTInfo payload; the imprint and nonce; the signed content type and message digest; the ESS signing-certificate(-v2) binding; the signature (RSA PKCS#1 v1.5, ECDSA or Ed25519); the signer's time-stamping EKU; each certificate's validity at `genTime`; and a chain to a configured root. RSASSA-PSS and SHA-512 imprints are not supported (we only issue SHA-256 requests).
- **Real-world check:** the verifier was run (locally, not committed) against published real tokens from Sigstore's staging TSA and IdenTrust's commercial TSA (`trailofbits/rfc3161-client` test fixtures, commit 92c16c2, Apache-2.0): valid tokens verify end to end, a broken signature is refused. Committed tests use only a fictional TSA, because fixtures must be fictional.
- **Storage:** a token is stored only after it verifies, as an artifact (`application/timestamp-reply`), with a `ledger.timestamped` entry `{checkpointSeq, checkpointHash, tsa, tsaUrl, genTime, serial, policy, artifactSha256}`. `adj ledger verify` covers the token file's hash; `adj ledger verify-timestamps` and the Ledger screen re-verify every token offline.
- **Demo:** a fictional in-process TSA (`demo_tsa.py`, ECDSA P-256, keys in `data/demo-tsa/`) answers real requests so the demo shows a verified timestamp without network. Its root is trusted only on the installation that made it.

## Consequences

- An operator can show an auditor that the history up to a checkpoint existed by a time vouched for by a third party.
- Writs (M3) can carry the token and the TSA's root so `verify.py` and the in-browser verifier check it too.
- Trust in the TSA is the owner's choice; Adjudicator ships no TSA roots.
