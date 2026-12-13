# ADR 0032: Risk-ranked reviews

- Status: accepted
- Date: 2026-12-13

## Context

v4 plan, W3 and M4. A full review of a 2,000-identity tenant is about 6,600 items. The queue was ordered by group, privilege and whether a rule suggested revoking, so a disabled account's ordinary group membership sat among thousands of routine ones, and a member of a group on a path to Global Administrator looked like any other member. Reviewers facing thousands of items tend to approve everything, so what needs a decision has to come first.

## Decision

- **A named level per item:** High, Elevated or Routine, from points with a reason each (table in `docs/risk.md`). Pure module `risk.py`; it reads the grant's facts and the recommendations already computed (including `tier0_path` and `sod_conflict`), so there's one source for each finding.
- **Not a score of anything.** The plan said "score"; CLAUDE.md forbids percentage scores. Points are only a sort key with reasons. The UI shows the level and the reasons with their points, and says it isn't a probability.
- **Unknown stays unknown:** no inactivity points without sign-in data. Break-glass accounts (from access settings) stay Routine with the reason.
- **Frozen with the item** (`facts.risk`) when the campaign is created, like the other facts, so a writ or a later look shows what the reviewer saw.
- **Queue order:** within each group, level, then points, then the previous order. Reviewer sheets gain a **Risk** column; it isn't signed, and sheets exported before it still import.
- **Measured** against labels the fixture generator writes from its story (`review-labels.json`), not from these rules: precision and recall are published in `docs/risk.md`, and a test fails if they drift from the code. Disabled and idle accounts are labelled from the same facts the rules use, which the docs say plainly.

## Consequences

- On the Pemberton tenant, 503 of 6,611 items are flagged (High or Elevated), including all 497 labelled ones; the 6 others are described in `docs/risk.md`.
- Changing a point value is a documented decision, and the measured numbers change with it.
- The fixture generator no longer deletes its whole output folder; it replaces only the files it writes (the README is hand-written).
