# Sample writ (evidence pack)

A writ exported from the **fictional** demo: Harbourline Dental Group (fictional), `harbourline.example`, NIST CSF 2.0, 1 September to 29 November 2026. It was built from a fresh `adj demo seed --apply` with:

```bash
adj export writ --tenant harbourline.example --framework nist-csf-2 --from 2026-09-01 --to 2026-11-29
```

- [`writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip`](writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip): the signed pack (format `adjudicator-writ/2`).
- [`summary.html`](summary.html): its report, copied out of the zip so you can open it without unzipping. It makes no network requests.
- [`oscal-assessment-results.json`](oscal-assessment-results.json) and [`oscal-poam.json`](oscal-poam.json): the writ's OSCAL 1.2.3 documents, copied out of the zip (see [`docs/oscal.md`](../oscal.md)).
- [`demo-tsa-root.pem`](demo-tsa-root.pem): the root certificate of the demo's **fictional** timestamp authority, for the OpenSSL check below. (It is only a public certificate.)

Everything in it is fictional. Check details are redacted, and the raw tool output is not included. The pack carries only the demo ledger's **public** key. The demo ledger holds three fictional tenants; this writ carries Harbourline's 205 entries, each with a Merkle proof, and leaves the other tenants' 75 entries out entirely. It also carries the demo's answered evidence request list (`requests/`).

## Verify it in a browser

Open [the in-browser verifier](https://danielguillaumont.github.io/adjudicator/verify/) (or `verify.html` from inside the zip), enter the key ID `c5c6462857bb30c6` and choose the zip. It runs on your machine and sends nothing anywhere.

## Verify it with Python

You need Python 3.10 or later and the `cryptography` package. Use `verify.py` from inside the zip, or `apps/api/adjudicator/writ_verify.py` from this repository (the same file).

```powershell
# PowerShell
python -m pip install cryptography
Expand-Archive .\writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip -DestinationPath .\writ
python .\writ\verify.py .\writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip --key-id c5c6462857bb30c6
```

```bash
# bash
python3 -m pip install cryptography
unzip -o writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip verify.py
python3 verify.py writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip --key-id c5c6462857bb30c6
```

Expected output:

```
Writ verified: 35 files match the signed manifest; 205 signed ledger entries are proven in checkpoint 281 (entries 1 to 280, root c99294a0277e4e53); key c5c6462857bb30c6.
note: The checkpoint is timestamped by Adjudicator Demo TSA (fictional) at 2026-12-13T09:07:44+00:00. The token names the checkpoint's hash; check the TSA's signature with `openssl ts -verify` (see README.txt).
```

## Check the timestamp with OpenSSL

The checkpoint's RFC 3161 token is `ledger/timestamp.tst` in the zip. It timestamps the checkpoint entry's hash:

```bash
unzip -o writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip ledger/timestamp.tst
openssl ts -verify -token_in -in ledger/timestamp.tst \
  -digest 7c084e9e888f3be1d788db44e331a3ee478d918a4020bb7a43519b15385cf1ee \
  -CAfile demo-tsa-root.pem
# Verification: OK
```

A real deployment uses a public TSA you choose (see [`docs/timestamps.md`](../timestamps.md)); then you check against that TSA's root instead.

Change any byte of any file in the zip and verification fails, naming that file. See [`docs/writs.md`](../writs.md) for what a writ contains and what verifying it proves.
