# Writs (evidence packs)

A **writ** is what you hand an auditor. It is a signed zip with one framework's evidence for one period: a readable report, the redacted check results, attached documents, rulings (attestations), exceptions and the ledger chain. It also includes a small script so the auditor can check offline that nothing was changed. There's a [sample from the fictional demo](sample-writ/README.md).

## Export one

**In the app:** go to **Writs**, pick the framework and the first and last day (UTC, inclusive), then select **Download writ**. **Preview the summary** opens the report without exporting anything.

**From the command line:**

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj export writ --framework nist-csf-2 --from 2026-09-01 --to 2026-11-29
```

```bash
# bash, from apps/api (or: docker compose exec api adj export writ ...)
.venv/bin/adj export writ --framework nist-csf-2 --from 2026-09-01 --to 2026-11-29
```

- `--tenant` takes a tenant ID or primary domain. It's needed only when there's more than one tenant.
- `--out` takes a file or a folder.

A period can't end in the future and covers at most 400 days. Every export is recorded in the ledger as **Writ exported**, with the manifest's and the zip's SHA-256, so you can later prove which writ you issued.

## What's inside

| File | What it is |
| --- | --- |
| `summary.html` | The report. It is self-contained and makes no network requests. It shows status at the end of the period (counts per status, no score), collection per tool with unknown days and gaps longer than the tool's usual interval, **coverage over the period** (days per status for each control with mapped checks), each control's status at the start and end with reasons, check changes, rulings, exceptions and gaps. |
| `controls.json` | Every control: status at the start and end, reasons, mapped checks, ruling, exceptions, and for controls with mapped checks, coverage and the status of every day (`dailyStatus`). |
| `controls/<ref>/results.json` | Redacted results of the control's mapped checks in the period. |
| `controls/<ref>/evidence/` | Documents attached to the control (PDF, PNG). |
| `runs.json`, `documents.json`, `rulings.json`, `exceptions.json` | Indexes, each item pointing at the ledger entry that recorded it. |
| `ledger/entries.jsonl` | The ledger chain from entry 1 to the head. Entries for other tenants are **sealed**: only their sequence number, hashes and signature are included. |
| `ledger/public-key.pem` | The ledger's public key. The private key never leaves `data/keys`. |
| `manifest.json` | Every file with its SHA-256 and size, the period, the ledger head and the public key. Signed with the ledger key. |
| `verify.py`, `README.txt` | The offline verifier and how to run it. |
| `raw/` | Raw tool output, **only** with `--include-raw` (or the checkbox). It is not redacted. |

## Redaction

On by default, and it can't be turned off for the summary and indexes:

- Check details were redacted when the results were imported.
- Ruling notes, exception justifications and owner names are redacted when the writ is built. User names, emails, object IDs and IP addresses become stable tokens.
- When redaction changed a note, its hash can no longer match the ledger. The verifier says so instead of failing.
- Raw tool output is included only on request, with a warning in the app, the CLI, `README.txt` and the summary.

## Verify one

You need Python 3.10+ and `pip install cryptography`. Nothing else, and no network.

```bash
python verify.py writ.zip --key-id aa2d13750372b753
```

`adj verify writ.zip` runs the same code. It checks, and names the file at the first problem:

1. **The zip is well formed:** no duplicate, absolute or `..` paths.
2. **The manifest's signature is valid** for the key it carries. With `--key-id`, the key must also be the one you expected.
3. **Every file matches** its SHA-256 in the manifest, and the zip holds nothing extra.
4. **The ledger chain is intact:** every link and signature from entry 1 to the head the manifest records.
5. **Every run, document, ruling and exception matches** the ledger entry that recorded it. Unredacted notes must match their ledgered hashes.

### What it proves, and what it doesn't

- A valid writ proves that the files are exactly what the holder of that key signed, and that they agree with a ledger history that existed up to the head.
- It doesn't prove whose key it is. Anyone can build a self-consistent pack with their own key. So the auditor should get the **key ID** from the tenant owner through a separate channel (`adj ledger key`, or the **Writs** screen) and pass it with `--key-id`.
- It also doesn't prove `verify.py` itself is honest. Use your own copy (`apps/api/adjudicator/writ_verify.py`) rather than the one inside the zip.
