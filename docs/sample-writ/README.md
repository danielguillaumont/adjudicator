# Sample writ (evidence pack)

A writ exported from the **fictional** demo: Harbourline Dental Group (fictional), `harbourline.example`, NIST CSF 2.0, 1 September to 29 November 2026. It was built from a fresh `adj demo seed --apply` with:

```bash
adj export writ --tenant harbourline.example --framework nist-csf-2 --from 2026-09-01 --to 2026-11-29
```

- [`writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip`](writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip): the signed pack (format `adjudicator-writ/2`).
- [`summary.html`](summary.html): its report, copied out of the zip so you can open it without unzipping. It makes no network requests.
- [`oscal-assessment-results.json`](oscal-assessment-results.json) and [`oscal-poam.json`](oscal-poam.json): the writ's OSCAL 1.2.3 documents, copied out of the zip (see [`docs/oscal.md`](../oscal.md)).
- [`demo-tsa-root.pem`](demo-tsa-root.pem): the root certificate of the demo's **fictional** timestamp authority, for the OpenSSL check below. (It is only a public certificate.)

Everything in it is fictional. Check details are redacted, and the raw tool output is not included. The pack carries only the demo ledger's **public** key. The demo ledger holds three fictional tenants; this writ carries Harbourline's 222 entries, each with a Merkle proof, and leaves the other tenants' 75 entries out entirely. It also carries the demo's answered evidence request list (`requests/`) and, since v4, the identity analysis of the last snapshot in the period: workload identities, paths to tier 0 and separation of duties (`identity/`), with the completed access review's quality summary. Since v5 it also carries the period's Conditional Access policies and changes, sign-in methods and Secure Score (`configuration/`), the policy repository's syncs with their commits (`configuration/policy-repository.json`) and the policy documents with their reviews (`documents/policy-documents.json`).

## Verify it in a browser

Open [the in-browser verifier](https://danielguillaumont.github.io/adjudicator/verify/) (or `verify.html` from inside the zip), enter the key ID `30e9e8df6e5f82aa` and choose the zip. It runs on your machine and sends nothing anywhere.

## Verify it with Python

You need Python 3.10 or later and the `cryptography` package. Use `verify.py` from inside the zip, or `apps/api/adjudicator/writ_verify.py` from this repository (the same file).

```powershell
# PowerShell
python -m pip install cryptography
Expand-Archive .\writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip -DestinationPath .\writ
python .\writ\verify.py .\writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip --key-id 30e9e8df6e5f82aa
```

```bash
# bash
python3 -m pip install cryptography
unzip -o writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip verify.py
python3 verify.py writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip --key-id 30e9e8df6e5f82aa
```

Expected output:

```
Writ verified: 42 files match the signed manifest; 222 signed ledger entries are proven in checkpoint 298 (entries 1 to 297, root 5f2f3c78d204e186); key 30e9e8df6e5f82aa.
note: The checkpoint is timestamped by Adjudicator Demo TSA (fictional) at 2026-12-17T21:45:44+00:00. The token names the checkpoint's hash; check the TSA's signature with `openssl ts -verify` (see README.txt).
```

## Check the timestamp with OpenSSL

The checkpoint's RFC 3161 token is `ledger/timestamp.tst` in the zip. It timestamps the checkpoint entry's hash:

```bash
unzip -o writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip ledger/timestamp.tst
openssl ts -verify -token_in -in ledger/timestamp.tst \
  -digest 4ced3c028fa94415b5839d61933fafad6a3d871762e19d7c5f8e5f55203fbf57 \
  -CAfile demo-tsa-root.pem
# Verification: OK
```

A real deployment uses a public TSA you choose (see [`docs/timestamps.md`](../timestamps.md)); then you check against that TSA's root instead.

Change any byte of any file in the zip and verification fails, naming that file. See [`docs/writs.md`](../writs.md) for what a writ contains and what verifying it proves.
