# ADR 0010: Writ (evidence pack) format

- Status: accepted
- Date: 2026-11-30
- Phase: 7

## Context

Phase 7 asks for a zip with these contents:

- a manifest listing every file with its SHA-256, the ledger range, the public key and a signature;
- a self-contained summary;
- per-control redacted results and manual evidence;
- a standalone verifier.

The acceptance criteria are:

- export then verify passes;
- editing any file makes verification fail and name the file;
- the summary passes the screenshot and accessibility checks;
- a sample is published.

Several choices were left open.

## Decisions

**Format `adjudicator-writ/1`** (layout in `docs/writs.md` and `adjudicator/writ.py`). The manifest is signed with the ledger's Ed25519 key over the canonical JSON of the manifest without its `signature` field. That is the same canonical JSON as ledger entries: sorted keys, no whitespace, UTF-8.

**The ledger travels with the writ, from entry 1.** A manifest that only stated the head would have to be taken on trust. With `ledger/entries.jsonl`, the verifier re-walks the chain and recomputes every hash it can.

**Other tenants are sealed, not dropped.** The chain is global (ADR 0006), so dropping entries would break the links. A sealed entry keeps only `seq`, `prevHash`, `entryHash` and `signature`. The verifier checks its link and signature but can't recompute its hash. That reveals how many entries other tenants have, and when, but nothing about them. A full entry that belongs to another tenant fails verification.

**Indexes are cross-checked against the ledger.** Each run, document, ruling and exception points to its ledger entry. The verifier requires:

- for runs: the run ID and artifact hash match;
- for documents: the file's SHA-256 is the ledgered one;
- for rulings and exceptions: the ID matches, and so does the SHA-256 of the note, justification and owner name.

Text the exporter redacted is flagged (`noteRedacted` etc.) and reported as not comparable instead of failing.

**One verifier, two entry points.** `adjudicator/writ_verify.py` imports only the standard library and `cryptography` (enforced by a test). It is copied into every writ as `verify.py`, and `adj verify` runs the same code. Python 3.10+ is enough for an auditor.

**Key identity is out of band.** A self-signed pack proves integrity, not origin. `--key-id` pins the expected key. `adj ledger key` and the Writs screen show the ID, and the docs tell auditors to get it separately and to prefer their own copy of the verifier.

**Exports are ledgered.** `writ.exported` records the framework, the period, the head covered, and the SHA-256 of the manifest and of the zip. The entry comes after the head the writ covers, so a writ never contains its own export record.

**What "status over the period" means in Phase 7.** For each control the writ gives:

- the status at the start of the period (00:00 UTC on the first day);
- the status at the end (the last microsecond of the last day, or now if earlier), with reasons;
- check changes between consecutive runs;
- collection per tool.

Phase 8 added daily status and measured coverage: `controls.json` carries `coverage` and `dailyStatus`, and the summary has a coverage table (ADR 0011). Adding fields doesn't change the format version, because the verifier checks hashes, not field lists.

**Collection gaps follow each tool's own rhythm.** All days without a run are counted as unknown. The summary also lists gaps longer than the tool's usual interval (the median between run days), so a weekly ScubaGear isn't reported as 78 separate gaps, but a missed week is. With fewer than two runs, every empty stretch is a gap.

**Summary page.** HTML with inline CSS only: no scripts, links, images or fonts. It uses the design system's document palette, with text darkened where needed for WCAG AA. The preview endpoint serves the same HTML with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'`, and the web proxy forwards that header. The Playwright screen checks load it at desktop and phone width with axe-core, like every other screen.

**Refusals.** No writ is built when:

- the ledger doesn't verify;
- the ledger is empty;
- the period is invalid (reversed, in the future, or longer than 400 days);
- a run, document, ruling or exception has no ledger entry.

Each message says what to do.

## Consequences

- Writ size grows with the global ledger (about 1 KB per entry). That is fine for years of daily runs. If it ever isn't, a later format can start from a signed checkpoint instead of entry 1.
- Changing what is hashed or signed needs a new format version. The verifier refuses unknown formats.
