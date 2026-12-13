# ADR 0021: Witness agreement and the Conflicting status

- Status: accepted
- Date: 2026-12-13

## Context

From v2, a tenant can collect from Maester, ScubaGear, Prowler and Microsoft TCM. Several of these test the same setting (legacy authentication, MFA for all users, MFA for admins), and they sometimes disagree: one tool counts a report-only Conditional Access policy, another requires it to be enforced; one tool's last run was before a change, another's after. Today the worse result silently decides a control's status, and the better one is invisible. An auditor needs to see both, and an operator needs to know which tool to believe and why.

Comparing every check mapped to a control would be wrong. A control such as PR.AA-03 maps checks that test different things (MFA, legacy authentication, authentication methods), so one passing and another failing is not a disagreement.

## Decision

- **Witness groups** (`catalogs/witnesses/witnesses.yaml`, schema `adjudicator.witnesses/1`) list checks from different tools that test the same setting. A group needs checks from at least two tools, a check belongs to one group only, and every group records the sources it was checked against (Maester test titles, Prowler check metadata, CISA SCuBA text; checked 2026-12-13). Near misses are recorded as `not_equivalent`, and the loader refuses a file that puts them in one group. v2 ships three groups: legacy authentication blocked; MFA for all users; MFA for administrators.
- **Disagreement**: within one group, among results inside the freshness window, one tool fails and another passes (all its group checks `pass` or `not_applicable`). Warnings, manual checks and errors neither agree nor disagree. A stale result never takes part.
- A control is affected when one of its mapped checks with a fresh result is in a disagreeing group; the other tool's check need not be mapped to the control.
- **Status precedence**: Excepted, then Failing when any failed mapped check is not contradicted, then **Conflicting**, then the existing rules. A clear failure is never softened into Conflicting, and a Failing control lists any disagreement in its reasons. No result takes precedence over another inside Conflicting; the reasons say so.
- The pure logic (`find_disagreement`, `control_disagreements`, `compute_status`) lives in `status.py`; dockets, timelines, writs, the overview and the portfolio all use it, so they always agree.
- **Surfaces**: a Witnesses panel on each docket (sources, latest results, freshness, the disagreement with runs linked); a Disagreements screen and `GET /api/witnesses/disagreements` (`?format=csv`, `?tenantId=`, `?at=`) across tenants; Conflicting counts on the overview and portfolio; a Conflicting day status on timelines.
- **Optional sources count per check** (also fixed in this milestone): a Prowler or TCM check counts towards a control only once that check has reported a result for the tenant. Before this, a TCM resource type the tenant doesn't baseline, or the older `microsoft.aad.*` spelling of an Entra type, made controls Partial for no reason. TCM's `microsoft.aad.*` types are now normalised to `microsoft.entra.*` on import.

## Consequences

- One new status. Existing statuses don't change unless two tools disagree. In the demo, Harbourline's legacy-auth change (Maester fails on day 52, ScubaGear's day-47 run still passes) stays Failing, because MT.1033 also fails with nothing contradicting it, and lists the disagreement. Ostrander's admin MFA policy goes report-only on day 84: Prowler fails, Maester passes, and CIS 5.2.2.1 is Conflicting from day 90.
- Groups are curated by hand. A wrong group would create false conflicts, so additions need a cited source for each tool, and the file is validated in tests.
- The disagreement report is at one moment with the default freshness window; a control's own window can differ.
