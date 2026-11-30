# ADR 0009: Overview, drift and the screen checks

- Status: accepted
- Date: 2026-11-30
- Phase: 6

## Context

Phase 6 adds the Overview and Runs screens and a design pass with two acceptance criteria. First, identity-verified screenshots of every screen from the demo seed. Second, axe-core checks with no serious violations. The Overview must not show a score, and days without a run must show as unknown.

## Decisions

### Drift is computed between consecutive runs of the same tool

`adjudicator/drift.py` is pure.

- **Drift events.** Each tool's runs are sorted by time and every adjacent pair is compared, newest first. A check that was skipped in either run is not a drift event, because a skip is not a result (ADR 0008). A move to a worse outcome counts as a regression.
- **The Runs diff** compares any two runs of the same tool and tenant. It defaults to the previous run, and the older run is always "before". Each change is one of: new failure, now passing, other change, new check, removed check.

### Collection coverage counts days, not percentages

`day_coverage` counts the UTC days in the last 30 that have at least one run of the tool. The rest are named as unknown. The UI says "Ran on 26 of the last 30 days; 4 days unknown." ScubaGear normally runs weekly, so it is shown in muted text. Only Maester gaps are highlighted. Measured period coverage of control status is Phase 8.

### Overview content

- **Per framework:** the count of controls in each status, with each count linking to the filtered docket.
- **Per tool:** the latest run and its age.
- **Drift:** the last 30 days, at most 12 events.
- **Stale rulings.**
- **Exceptions:** those expiring in the next 30 days, and those that expired in the last 30.

The page has no score and no percentages.

### Screen checks are Playwright tests, not separate scripts

The v0.3 capture scripts (`scripts/v03/` at tag `v0.3.0`) were a separate Node and PowerShell toolchain. Their core idea is ported into the Playwright suite, which already starts a throwaway, seeded API:

- `e2e/readiness.ts` holds a pure classifier with the reason codes `wrong-page`, `explicit-ui-error`, `loading` and `missing-content`. It has unit tests in `tests/readiness.test.mjs`.
- `e2e/screens.spec.ts` loads every screen at 1440 px and 390 px wide. For each, it waits until the classifier says the screen is the expected page, shows the expected heading, fictional tenant and content, has no loading placeholder (`data-loading`) and no error alert. Then it checks that the page has no horizontal scroll and that axe-core (WCAG 2.0/2.1 A and AA) finds no serious or critical violations.
- **Playwright projects:**
  - `e2e` (`npm run test:e2e`, run in CI) runs these checks.
  - `capture` (`npm run screenshots`) runs the same checks and also saves `docs/screenshots/*.png`. A screenshot is never taken of a screen that failed a check.

### Accessibility fixes from the first axe run

- **Element defaults in the base layer.** The resets in `globals.css` are now inside `@layer base`. Unlayered, `button { color: inherit }` overrode Tailwind utilities, so primary buttons showed light text on gold (2.3:1). They now show `text-inverse` on gold (6.7:1).
- **`text-muted` raised** from `#88847D` to `#948F87`. It now meets 4.5:1 on every surface, including the active row (4.7:1).
- **Wide tables** sit in `TableScroll`, a labelled `role="region"` with `tabIndex=0`, so keyboard users can scroll them.
- **Inline links** inside sentences are underlined, not marked by colour alone.

## Consequences

- Any new screen gets an entry in `SCREENS` in `e2e/screens.spec.ts`. CI then holds it to the same identity, overflow and accessibility bar.
- `@axe-core/playwright` 4.14.0 is a dev dependency, pinned exactly. It was the newest release more than two weeks old.
