"""Demo seeding for the fictional Harbourline Dental Group tenant.

Dry run by default. The fixture story arrives in Phase 1 and the importers in
Phase 2; until then the seeder reports that there is nothing to seed.
"""

from __future__ import annotations


def seed_demo(*, apply: bool) -> int:
    mode = "apply" if apply else "dry run"
    print(f"Demo seed ({mode}): no demo data is available in this version yet.")
    return 0
