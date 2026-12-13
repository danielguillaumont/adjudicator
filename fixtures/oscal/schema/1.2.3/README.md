# OSCAL 1.2.3 JSON schemas (vendored, unmodified)

From the NIST OSCAL release v1.2.3, asset `oscal-1.2.3.zip`
(https://github.com/usnistgov/OSCAL/releases/tag/v1.2.3, downloaded 2026-12-13,
zip SHA-256 `eefb4ec5b1383d3b15fca27e0b63bc84b8661d6ee17e4f92acb437606e9ee982`), `json/schema/`.

OSCAL is a work of the U.S. government (NIST), in the public domain in the United
States and dedicated worldwide under CC0 1.0. Source: National Institute of
Standards and Technology, https://pages.nist.gov/OSCAL/. These files are unchanged.

Used only by tests to validate Adjudicator's OSCAL exports. The schemas' token
pattern uses `\p{L}` and `\p{N}`, which Python's `re` can't compile; the test
validator translates them in memory (see `apps/api/tests/oscal_schema.py`).

```
4034e2032332dbf597e59e0646ec16c2c31df992962490371e91f47b219ff42c  oscal_assessment-results_schema.json
ab95836e9e8dfeb6fde80007f6cc76fa3192f595d427c751a3f3923c3f474fc2  oscal_catalog_schema.json
ed28b68c8e56cc7d39f0c6076a5d7da3e8100fbe25abf5bb731120bd34f8817e  oscal_mapping_schema.json
f4fd94487408a9589954b5b92d88965c984d4f79b85365cc574b860898759437  oscal_poam_schema.json
7c5ff5a92683b6a80ce6a3474dea04e0ea8680a4ecb60702ffa08ebfc677e6cb  oscal_profile_schema.json
```
