# Independent timestamps (RFC 3161)

Every ledger entry is signed by a key on your machine. That proves the record wasn't edited, but on its own it can't prove *when* the record existed: whoever holds the key could, in principle, write a whole new history later. An **RFC 3161 timestamp** from an independent Time Stamping Authority (TSA) closes that gap: the TSA signs "this hash existed at this time", and anyone can check it offline with the TSA's root certificate.

Adjudicator timestamps **checkpoints** (see [the ledger](ledger.md#checkpoints-and-proofs-since-v3)). A checkpoint commits to every entry before it, so one timestamp vouches for the whole history up to that point.

## Off by default; only a hash leaves

Nothing is sent anywhere until you set a TSA. When you do, each request carries **only the checkpoint entry's 32-byte SHA-256 hash** and a random nonce. No tenant name, no results, no file. The TSA learns that a hash was timestamped, and when.

## Turn it on

Pick a TSA you trust and download its root certificate (PEM). Public RFC 3161 services include [FreeTSA](https://freetsa.org/), DigiCert (`http://timestamp.digicert.com`) and Sectigo (`http://timestamp.sectigo.com`); check each one's terms, and prefer one your auditor recognises.

```powershell
# PowerShell
$env:ADJ_TSA_URL = "https://freetsa.org/tsr"
$env:ADJ_TSA_ROOTS = "C:\adjudicator\tsa-roots.pem"   # the TSA's root certificate(s)
.\.venv\Scripts\adj ledger timestamp
```

```bash
# bash
export ADJ_TSA_URL=https://freetsa.org/tsr
export ADJ_TSA_ROOTS=/path/to/tsa-roots.pem
.venv/bin/adj ledger timestamp
```

`adj ledger timestamp` makes a checkpoint if there is nothing new to cover, asks the TSA, **verifies the token before storing it**, and records a **Checkpoint timestamped (RFC 3161)** ledger entry. With a TSA set, the Ledger screen also shows **Get a timestamp**. A TSA that can't be reached, or a token that doesn't verify, never blocks anything else: nothing is stored and the reason is shown.

## In writs

With a TSA set, exporting a writ also timestamps the writ's checkpoint, and the writ carries the token (`ledger/timestamp.tst`). If the TSA doesn't answer, the writ is exported without one. An auditor checks the token with OpenSSL and the TSA's root; the writ's `README.txt` has the exact command, and [writs.md](writs.md) explains the rest.

## Verify

```bash
adj ledger verify              # the chain, signatures, artifacts (the token files) and checkpoint roots
adj ledger verify-timestamps   # every token again, offline, against ADJ_TSA_ROOTS
```

A token verifies when: the TSA's response is a valid CMS SignedData over a TSTInfo; the TSTInfo names exactly the checkpoint's hash (SHA-256) and the request's nonce; the signed attributes bind the TSTInfo and the TSA's certificate; the signature verifies; and the TSA's certificate is for time-stamping, was valid at the timestamp's time, and chains to one of your trusted roots. The Ledger screen re-checks the same on every load.

The verifier was cross-checked against real tokens from Sigstore's staging TSA and IdenTrust's commercial TSA (published test fixtures of `trailofbits/rfc3161-client`, commit 92c16c2): signatures, certificate bindings and chains all verify, and a token with a broken signature is refused. Tests use only a fictional TSA.

## The demo

`adj demo seed` timestamps its final checkpoint with **Adjudicator Demo TSA (fictional)**, an in-process TSA whose keys are made on first use in `data/demo-tsa/`. It answers real RFC 3161 requests but proves nothing about time; it exists so the demo shows a verified timestamp without any network. Its root is trusted only on the installation that created it.

Details: [ADR 0024](adr/0024-rfc3161-timestamps.md).
