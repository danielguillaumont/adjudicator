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

## Import catalogs and baselines

Any OSCAL catalog can become an Adjudicator framework, optionally narrowed by a profile such as an SP 800-53 baseline. For example, SP 800-53 rev5 Moderate from NIST's [oscal-content](https://github.com/usnistgov/oscal-content) (`nist.gov/SP800-53/rev5/json/`):

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj catalog import-oscal NIST_SP-800-53_rev5_catalog.json --key nist-800-53-r5-moderate `
  --profile NIST_SP-800-53_rev5_MODERATE-baseline_profile.json --source https://github.com/usnistgov/oscal-content
```

```bash
# bash
.venv/bin/adj catalog import-oscal NIST_SP-800-53_rev5_catalog.json --key nist-800-53-r5-moderate \
  --profile NIST_SP-800-53_rev5_MODERATE-baseline_profile.json --source https://github.com/usnistgov/oscal-content
```

What's kept: each control's reference (its `label`, such as `AC-2(1)`), title, family and statement, with parameters shown as `[Assignment: …]`. Withdrawn controls are skipped. Profiles select with `include-all`, `include-controls` / `exclude-controls` (`with-ids`, `with-child-controls`); `merge` and `modify` aren't applied, because Adjudicator doesn't change control text. The import is recorded in the ledger with the files' hashes. Frameworks that ship with Adjudicator can't be replaced.

Checked against NIST's rev5.2.0 files on 2026-12-13: the catalog imports 1,014 controls and enhancements, and the Low, Moderate, High and Privacy baselines select 149, 287, 370 and 96, the SP 800-53B counts. Importing NIST's CSF 2.0 OSCAL catalog reproduces the shipped CSF catalog exactly (a test).

The text you import stays in your database. Adjudicator itself ships full text only for CSF 2.0 and CISA SCuBA.

## Crosswalks and derived mappings

A crosswalk relates one framework's controls to another's. Import one in the OSCAL mapping model and Adjudicator **derives** mappings: a check approved for a source control becomes evidence for each target control the crosswalk relates it to (NIST IR 8477 relationships `equal-to`, `equivalent-to`, `subset-of`, `superset-of` and `intersects-with`; `no-relationship` derives nothing).

```bash
.venv/bin/adj catalog import-crosswalk csf-to-800-53.json --source nist-csf-2 --target nist-800-53-r5-moderate \
  --target-catalog NIST_SP-800-53_rev5_catalog.json
```

`--source-catalog` / `--target-catalog` translate OSCAL control ids (`ac-2.1`) to references (`AC-2(1)`) when the mapping uses ids.

Derived mappings are labelled **Derived (crosswalk)** with the reason in their rationale. They follow the approvals they come from: reject the check's mapping to the source control and the derived ones are withdrawn; approve it again and they come back. A decision you make on a derived mapping itself is never overridden. `adj catalog derive` recomputes them by hand.

NIST publishes its CSF 2.0 to SP 800-53 rev5 crosswalk through the OLIR programme (the Cybersecurity and Privacy Reference Tool), as a spreadsheet, not yet in the OSCAL mapping model. Converting it is on the roadmap once the file can be fetched and its layout checked.
