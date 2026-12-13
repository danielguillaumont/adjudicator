# OSCAL export

Adjudicator exports what it knows about a tenant, framework and period as [OSCAL](https://pages.nist.gov/OSCAL/) 1.2.3, NIST's machine-readable format for security assessments, so a GRC tool or an assessor can read it without retyping anything.

- **Assessment Results:** one finding per control (its status at the end of the period, with reasons), one observation per mapped check (the period's results summarised, the latest outcome and tool) and per attached document, and back-matter resources that point at the evidence files with their SHA-256 hashes.
- **POA&M** (plan of action and milestones): an item and a risk for every Failing, Partial or Conflicting control, and every control under an active exception as an **approved deviation** with the exception's expiry as its deadline. If nothing is open, there is no POA&M (OSCAL requires at least one item).

Both are built from exactly the content a writ is built from, so they can't say anything the writ doesn't.

## Get them

**Signed, inside a writ:** every writ has `oscal/assessment-results.json` and, when anything is open, `oscal/poam.json`. They're listed in the signed manifest like every other file, and the evidence hashes they cite are the files next to them.

**Unsigned, on their own:**

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj export oscal --framework nist-csf-2 --from 2026-09-01 --to 2026-11-29
.\.venv\Scripts\adj export oscal --framework cisa-scuba --from 2026-09-01 --to 2026-11-29 --kind poam
```

```bash
# bash
.venv/bin/adj export oscal --framework nist-csf-2 --from 2026-09-01 --to 2026-11-29
.venv/bin/adj export oscal --framework cisa-scuba --from 2026-09-01 --to 2026-11-29 --kind poam
```

Or `GET /api/writs/oscal?framework=&from=&to=&kind=assessment-results|poam`, or the **OSCAL** links on the Writs screen. These record nothing in the ledger.

## How statuses map

OSCAL's objective status has only two states, so Adjudicator never claims more than its evidence shows:

| Adjudicator | OSCAL `state` | OSCAL `reason` |
| --- | --- | --- |
| Satisfied, evidence current | `satisfied` | `pass` |
| Partial, Failing | `not-satisfied` | `fail` |
| Conflicting, No evidence, Excepted, or any status gone stale | `not-satisfied` | `other` |

The exact status, its label, whether it's stale and the reasons are kept as properties in the `https://danielguillaumont.github.io/adjudicator/ns/oscal` namespace, and owner rulings and exceptions appear in the finding's remarks. There are no scores or percentages.

## What it is not

- There is no OSCAL assessment plan or SSP. `import-ap` points at a back-matter resource describing how the results were collected. A full SSP is a GRC tool's job (see the v3 plan's out-of-scope list).
- Control IDs are the framework's own refs. A ref that isn't a valid OSCAL token (CIS's `1.1.1`) is prefixed (`ctl-1.1.1`) and the original kept in a `control-ref` property. They aren't linked to a specific OSCAL catalog yet; that comes with OSCAL catalog import (v3 M5).
- Like the rest of a writ, check details, notes and names are redacted.

## Validation

Every export in the test suite is validated against the official OSCAL 1.2.3 JSON schemas, vendored unchanged in `fixtures/oscal/schema/1.2.3/` (public domain, from NIST's release; see its README). See ADR 0026.
