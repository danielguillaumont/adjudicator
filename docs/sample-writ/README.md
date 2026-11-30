# Sample writ (evidence pack)

A writ exported from the **fictional** demo: Harbourline Dental Group (fictional), `harbourline.example`, NIST CSF 2.0, 1 September to 29 November 2026. It was built from a fresh `adj demo seed --apply` with:

```bash
adj export writ --tenant harbourline.example --framework nist-csf-2 --from 2026-09-01 --to 2026-11-29
```

- [`writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip`](writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip): the signed pack.
- [`summary.html`](summary.html): its report, copied out of the zip so you can open it without unzipping. It makes no network requests.

Everything in it is fictional. Check details are redacted, and the raw tool output is not included. The pack carries only the demo ledger's **public** key.

## Verify it

You need Python 3.10 or later and the `cryptography` package. Use `verify.py` from inside the zip, or `apps/api/adjudicator/writ_verify.py` from this repository (the same file).

```powershell
# PowerShell
python -m pip install cryptography
Expand-Archive .\writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip -DestinationPath .\writ
python .\writ\verify.py .\writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip --key-id 24e5402c2b0ed988
```

```bash
# bash
python3 -m pip install cryptography
unzip -o writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip verify.py
python3 verify.py writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip --key-id 24e5402c2b0ed988
```

Expected output:

```
Writ verified: 27 files match the signed manifest; ledger entries 1 to 101 form an unbroken signed chain (head 75dd08d391336973); key 24e5402c2b0ed988.
```

Change any byte of any file in the zip and verification fails, naming that file. See [`docs/writs.md`](../writs.md) for what a writ contains and what verifying it proves.
