# ADR 0026: OSCAL Assessment Results and POA&M export

- Status: accepted
- Date: 2026-12-13

## Context

v3 plan, W3 and M4. OSCAL is NIST's open, machine-readable format for exchanging control catalogs, plans and assessment results. Adjudicator's evidence is already structured (controls, named statuses with reasons, check results, documents, rulings, exceptions, hashes), so it maps onto OSCAL's assessment layer without inventing anything. Checked 2026-12-13: the current OSCAL release is v1.2.3 (usnistgov/OSCAL tags; release asset `oscal-1.2.3.zip`, SHA-256 `eefb4ec5…e982`), whose JSON schemas define the Assessment Results and POA&M models used here.

## Decision

- **Pure module** `oscal_export.py` builds both documents from `WritContent`, the same content the writ and its summary come from. Writs carry them under `oscal/`, covered by the signed manifest. `adj export oscal` and `GET /api/writs/oscal` give unsigned copies and record nothing.
- **Status mapping** (OSCAL's objective status is `satisfied` / `not-satisfied`): only a current Satisfied is `satisfied`/`pass`; Partial and Failing are `not-satisfied`/`fail`; Conflicting, No evidence, Excepted and anything stale are `not-satisfied`/`other`. Adjudicator's own status, label, staleness and reasons ride along as namespaced properties. No score.
- **Observations** summarise each mapped check's results in the period (counts per outcome, latest outcome, tool) rather than one observation per daily result, which would bloat the document without adding meaning; the per-result detail is in the linked `results.json`, whose SHA-256 is in a back-matter `rlink`.
- **POA&M** holds Failing, Partial and Conflicting controls as `open` risks and controls under an active exception as `deviation-approved` with the exception's expiry as `deadline`. No Evidence is a gap in evidence, not a known weakness, so it stays out of the POA&M (it is in the Assessment Results). No POA&M is produced when nothing is open, because OSCAL requires at least one item.
- **Identifiers:** UUIDs are UUIDv5 over the tenant, framework, period, generation time and the object, so one export is internally consistent and reproducible. Control refs that aren't OSCAL tokens get a `ctl-` prefix.
- **No assessment plan:** `import-ap` (required) points at a back-matter resource describing the collection method.
- **Validation:** the official 1.2.3 JSON schemas are vendored unchanged in `fixtures/oscal/schema/1.2.3/` (NIST, public domain / CC0). Tests validate every export with `jsonschema` 4.26.0 (new dev-only dependency: the standard JSON Schema validator for Python; with its pinned dependencies). The schemas' token pattern uses `\p{L}`/`\p{N}`, which Python's `re` can't compile; the test helper translates them in memory to equivalent classes.

## Consequences

- A writ now also feeds OSCAL-aware tools directly, with hashes tying each observation to the signed evidence.
- Control IDs aren't bound to an OSCAL catalog's IDs until catalog import (M5); a consumer matching against NIST's own CSF or 800-53 catalog may need to normalise case.
- OSCAL also defines constraints beyond the JSON schema (Metaschema constraints, e.g. reference integrity). Tests check the references Adjudicator emits resolve; a full Metaschema validator (oscal-cli) is not run.
