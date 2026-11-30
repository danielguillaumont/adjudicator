# ADR 0011: Timeline and period coverage

- Status: accepted
- Date: 2026-11-30
- Phase: 8

## Context

Phase 8 asks for three things per control:

- a daily status strip, with **unknown** for days without a run;
- period coverage such as "Satisfied on 84 of 90 days · Failing 3 · Unknown 3", computed from runs and never interpolated;
- a list of check transitions with links to both runs.

The writ also gains a coverage table. The acceptance criteria require exact numbers on the fixture story, and that no day without a run is ever counted as satisfied.

That leaves open what "a day without a run" means for a control, because controls are mapped to checks from tools that run on different schedules.

## Decisions

**A day is observed when a tool with checks mapped to the control ran that day (UTC).**

- Maester's daily run observes a control mapped to MT checks.
- A control mapped only to ScubaGear checks is observed on ScubaGear days. With weekly ScubaGear, that's one day in seven; the rest are **unknown**.
- A control mapped to both is observed on any day either tool ran.

We considered "any run of any tool". It would have made weekly-only controls look observed every day on the strength of runs that say nothing about them, so we rejected it.

**An observed day's status is the docket status at the end of that day.** It is computed by the same `compute_status`, so the timeline can never disagree with **View as of** for the same day. That uses the latest result of each mapped check as of that moment, so a weekly check's result counts on the Maester days in between, until it goes stale. This isn't interpolation: it is what the docket showed on that day, and freshness bounds it.

**Satisfied on stale evidence counts as Stale.** The status rules keep "stale" as an overlay on any status. For coverage, a satisfied day backed by evidence older than the control's freshness window is counted as **Stale**, not Satisfied, so "Satisfied on N days" never relies on old evidence. Failing, Partial and Excepted keep their name, because the overlay doesn't change what they claim.

**Today counts only up to now.** A run later today hasn't happened yet, so it can't observe today.

**Controls without mapped checks have no timeline.** No run can observe them. The API returns every day as unknown with that reason, the UI says so, and the writ leaves them out of the coverage table.

**Changes come from `drift.drift_events`.** That is the same rule as the Overview and the writ: consecutive runs of the same tool, ignoring new, removed and skipped checks. Each event now also carries the previous run's ID, so the UI links both runs. The runs before the period are loaded too, so a change on the first day is still found.

**Pure core, thin query layer.**

- `timeline.py` (pure) holds the rules.
- `period.py` holds the shared period validation for writs and timelines.
- `history.py` only queries: one query for results, one for runs, and the existing manual-evidence and exception loaders.

A framework's timelines take about 0.3 s on the demo.

## Consequences

- Coverage for weekly tools is low by construction (12 of 90 days for ScubaGear-only controls in the demo). The docs say why, instead of hiding it.
- The writ's `controls.json` gains `coverage` and `dailyStatus`. Adding fields doesn't change the writ format version.
