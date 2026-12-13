# ADR 0027: OSCAL catalog and profile import, crosswalks and derived mappings

- Status: accepted
- Date: 2026-12-13

## Context

v3 plan, W3 and W6, M5. Owners assessed against SP 800-53 (or their own OSCAL catalogs) had to rebuild the framework by hand, and evidence mapped to one framework didn't count for another even where NIST says they overlap. Checked 2026-12-13: NIST's `usnistgov/oscal-content` (commit `f0de6d8`) publishes OSCAL catalogs for CSF 2.0 (v1.2.1) and SP 800-53 rev5.2.0 with the Low, Moderate, High and Privacy baseline profiles. The CSF 2.0 to SP 800-53 rev5 crosswalk is published by NIST's OLIR programme through CPRT as a spreadsheet, not as an OSCAL mapping; OSCAL 1.2.3 defines the mapping model (`mapping-collection`) with IR 8477 relationships.

## Decision

- **`oscal_import.py` (pure)** turns an OSCAL catalog, optionally narrowed by a profile, into the same `Catalog` the YAML catalogs use. Refs come from the unclassed `label` prop; statements are rendered with parameters as `[Assignment: …]`; withdrawn controls are skipped; controls of class `category` (CSF) become part of the family. Profiles: `include-all`, `include-controls`/`exclude-controls` with `with-ids` and `with-child-controls`; `matching` is refused; `merge`/`modify` aren't applied. Size and JSON-depth limits as for every upload.
- **`oscal_store.py`** stores an imported catalog as a framework (never replacing a shipped key) with a `catalog.imported` ledger entry, and a crosswalk as `crosswalk_pairs` rows (migration 0010) with a `crosswalk.imported` entry.
- **Derived mappings** (new origin `derived`, migration 0010): for every approved non-derived mapping from check C to control S, and every stored pair S → T whose relationship is equal-to, equivalent-to, subset-of, superset-of or intersects-with, C is mapped to T as `derived`, approved, with the chain in the rationale. They are recomputed after a crosswalk import, after any mapping decision or owner mapping, after a catalog sync, and by `adj catalog derive`; a `mappings.derived` ledger entry records each change. Derivation is one hop (derived mappings never feed further derivation) and never overrides a person's decision on a derived mapping (`decided_by` set). A derived mapping whose basis is gone is set to rejected with the reason; it comes back if the basis returns.
- **Licensing:** SP 800-53 text is public domain, but CLAUDE.md allows shipped full text only for CSF 2.0 and SCuBA, so 800-53 is imported by the owner at runtime and never committed. The test fixtures are NIST's CSF 2.0 OSCAL catalog (allowed) and fictional example content.
- **No NIST crosswalk data is shipped yet.** The official file couldn't be fetched from this environment (csrc.nist.gov is outside the network allowlist) and its layout couldn't be checked, so no converter was guessed. It's on "Waiting on Daniel".

## Consequences

- An owner can assess SP 800-53 baselines (or any OSCAL catalog) with the same dockets, statuses, writs and OSCAL export as the shipped frameworks.
- Importing NIST's CSF 2.0 OSCAL catalog in a test reproduces the shipped catalog and found one extraction error in it (RC.RP-06 had "incident- related"); the extractor and catalog are fixed.
- Derived mappings make a crosswalk's claims visible and reversible per mapping, but they are only as good as the crosswalk; the rationale names it.
