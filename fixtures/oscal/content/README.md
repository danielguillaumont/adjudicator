# OSCAL content for tests

- `NIST_CSF_v2.0_catalog.json`: NIST Cybersecurity Framework 2.0 in OSCAL, unchanged, from
  [usnistgov/oscal-content](https://github.com/usnistgov/oscal-content) `nist.gov/CSF/v2.0/json/`
  at commit `f0de6d8d8c059d374f15e0ae07508d82e370fc1d` (fetched 2026-12-13; SHA-256
  `0ac12904a4bcd877ec91be8e7ddc27278c88b0088c7db77d60ee24918e2563e2`). Public domain (U.S.
  government work) and CC0 worldwide. Source: National Institute of Standards and Technology.
  Used to check that importing OSCAL reproduces Adjudicator's shipped CSF 2.0 catalog.
- `example-catalog.json`, `example-profile.json`, `example-mapping.json`: **fictional**
  controls ("Example Controls"), a baseline and a CSF-to-example crosswalk, written for these
  tests. They exercise nesting, withdrawn controls, parameters, CSF-style categories, profile
  include/exclude and every mapping relationship kind. They are not real guidance.

All four validate against the OSCAL 1.2.3 schemas in `../schema/1.2.3/`.

NIST SP 800-53 rev5 is not vendored: Adjudicator ships full text only for CSF 2.0 and
CISA SCuBA. Import it yourself from oscal-content (see `docs/oscal.md`).
