# Statuses

Adjudicator never shows a percentage score. Every status is named and comes with a reason. The only number shown as a share is **measured period coverage** ("Satisfied on 84 of 90 days"), counted from real runs.

## Days without a run are unknown

If no run covers a day, that day is **Unknown**. It is never counted as passing, and it is never interpolated from the days around it.

## Control status

Computed for one tenant, one control and one point in time, using **approved** mappings only.

| Status | Rule |
| --- | --- |
| **Excepted** | An unexpired exception exists for the control. Takes precedence over everything below. |
| **Failing** | The latest result of a mapped check is `fail`, and no other source contradicts that failure (see Conflicting). |
| **Conflicting** | Two tools test the same setting and their fresh results disagree: one fails, the other passes. Shown with both results side by side; neither takes precedence. |
| **Partial** | No `fail`, but at least one latest result is `warn`, `manual` or `error`, or some mapped checks have no result yet. |
| **Satisfied** | Every mapped check's latest result is `pass` or `not_applicable`. |
| **No evidence** | No mapped check has any result, and no manual evidence exists. |
| **Stale** | An overlay on any status above: the latest result is older than the control's freshness window (default 7 days), or a policy document attached to the control is past its review date. |

Check outcomes come from the tools as `pass`, `fail`, `warn`, `manual`, `skipped`, `error` or `not_applicable`. A `skipped` result counts as "no result" for that check.

Details that follow from these rules:

- **Latest** means the newest result in a run executed at or before the point in time. If the newest result is `skipped`, the check has no result; an older pass is never reused.
- **Stale** applies when *any* mapped check's latest result is older than the window. The reason names the checks and the oldest date. A policy document past its next review date also makes the controls it supports Stale, with a reason naming the document and the due date ([documents.md](documents.md)). A long gap in collection (the demo's outage on days 60 to 64) therefore shows as Stale, never as a fresh pass.
- **Manual evidence only** (files attached, no check results) is **Partial**: there is evidence, but nothing was tested.
- **No approved mapping and no files** is **No evidence**.
- An **exception** applies from its start until its expiry (at most 365 days). After that the control returns to its computed status, and the exception moves to the Expired list.
- Every status can be computed for any past moment: `?at=` on the API, or **View as of (UTC day)** on the Dockets screen, which shows the end of that day. The history shows what was known then. Past views are read-only.

### Conflicting: when sources disagree

Some settings are tested by more than one tool. **Witness groups** (`catalogs/witnesses/witnesses.yaml`) list checks from different tools that test the same setting, for example "Legacy authentication is blocked": Maester MT.1009, Prowler `entra_legacy_authentication_blocked` and ScubaGear MS.AAD.1.1v1. A group is added only when each tool's own description plainly tests the same setting; near misses (different thresholds, phishing-resistant versus any MFA) are recorded as not equivalent.

- A group **disagrees** when, among results inside the control's freshness window, at least one tool fails and another passes (all its checks in the group `pass` or `not_applicable`). A warning, manual check or error neither agrees nor disagrees. A stale pass never contradicts a fresh fail.
- A control is affected when one of its mapped checks, with a fresh result, is in a group that disagrees. The other tool's check doesn't have to be mapped to the control: it's a witness to the same setting.
- **Precedence**, explicit and the same everywhere: Excepted first. Then **Failing**, if any mapped check failed and that failure isn't contradicted (a clear failure is never softened). Then **Conflicting**. Then the usual rules. A Failing control that also has a disagreement says so in its reasons.
- The docket's **Witnesses** panel shows every source that tests the control, with each check's latest result and whether it's fresh, and the disagreement with both runs linked. The **Disagreements** screen and `GET /api/witnesses/disagreements` (also `?format=csv`) list every disagreement across tenants.
- On a timeline, a Conflicting day is its own status. It is not counted as Satisfied.

### Optional sources

Maester and ScubaGear are the core sources: their mapped checks always count, and a mapped check with no result yet makes a control Partial. **Prowler, Microsoft TCM and custom checks (since v5) are optional.** One of their mapped checks counts towards a control only once the tenant has collected from that source **and that check has reported a result** for the tenant, at or before the moment being shown. A TCM resource type nobody baselines, or a Prowler check outside the scan, isn't missing evidence. A tenant that never runs Prowler is not held to Prowler's checks, and its controls don't turn Partial just because Prowler support exists. The same rule applies to each day of a timeline. If every check mapped to a control is from an optional source the tenant hasn't used, the control reads "No results yet" rather than "No approved check mapping".

## Rulings (attestations)

A ruling records a person's decision on a control (`effective`, `ineffective`, `not_applicable`) with a note. It stores a fingerprint of the evidence at the time: each mapped check's latest **outcome** plus the hashes of attached files (ADR 0008). A new run with the same outcome does not make a ruling stale; a changed outcome, a new or removed mapping, or a new file does.

| Status | Rule |
| --- | --- |
| **Current** | The evidence fingerprint is unchanged and the ruling is within its freshness window (default 90 days). |
| **Stale** | The evidence changed since the ruling, or the ruling is older than its freshness window. The UI names the check, the change and the day the new outcome began. |

## Period coverage (timeline)

Each docket's **Over the period** section and every writ show a status for each day of a period, measured from runs.

- **A day has a status only if a tool with checks mapped to the control ran that day** (UTC). For example, Maester for MT checks or ScubaGear for MS checks. That status is the control's status at the end of the day, by the rules above.
- **Every other day is Unknown.** For a control mapped only to a weekly ScubaGear run, six days in seven are unknown. That is the honest answer, not a gap in the product.
- **A satisfied day whose evidence is older than the control's freshness window counts as Stale**, not Satisfied.
- A control with no mapped checks has no daily status.
- **Coverage** counts the days per status: "Satisfied on 78 of 90 days · Stale 3 · Partial 4 · Unknown 5". The counts always add up to the days in the period.
- **Check changes** list every mapped check whose result changed between two consecutive runs of the same tool, with links to both runs.

## Access reviews (Excommunicado)

| Status | Rule |
| --- | --- |
| **Unreviewed** | The access grant appeared after the last completed campaign that covered its scope. |
| **Current** | The grant was reviewed and has not changed since. |
| **Stale** | The grant was reviewed, but the underlying assignment changed afterwards. |

The newest completed access review (campaign) whose scope covers a grant decides its status. A grant that no completed review has ever covered is also **Unreviewed**. It is counted separately, as "never in a review's scope", so the headline only counts what's new since a review. "Changed" means the account was enabled or disabled, its privilege changed, or the assignment itself changed; a new sign-in doesn't count. See [access-reviews.md](access-reviews.md#coverage-and-staleness).

Inside a completed review, each item also shows what the latest snapshot says now: **Unchanged**, **Changed since** or **Gone**. Gone usually means a revocation was carried out.

### Revocations (Excommunication)

Each revoke decision in a completed review becomes a revocation. Only a snapshot taken **after** the review (or after Adjudicator carried it out) can settle it.

| Status | Rule |
| --- | --- |
| **Revoked (pending verification)** | Planned, or carried out by Adjudicator, and no later snapshot yet. |
| **Revoked (verified)** | A later snapshot no longer shows the access. |
| **Revocation not observed** | A later snapshot still shows the access. |
| **Blocked** | A guardrail stops Adjudicator from changing it (break-glass account, the operator's own account, the last Global Administrator, or no identifiers to remove it with). The reason is shown. |
| **Failed** | Direct execution got an unexpected error, and the batch stopped there. |

See [remediation.md](remediation.md#4-verify).

## Unknown data from Microsoft Graph

An identity snapshot says what it couldn't see. There are three cases:

| Shown as | Meaning |
| --- | --- |
| **Partial snapshot** | A section couldn't be read, usually because a permission wasn't granted. The snapshot names the permission (for example `Directory.Read.All` for delegated grants). |
| **Unknown** | The tenant's licence doesn't provide the data. Sign-in activity needs Microsoft Entra ID P1 or P2, and PIM eligibility needs P2. The reason is shown. |
| **No sign-in recorded** | The licence is there, but Microsoft Entra has no sign-in for that person. This is not "never signed in": Entra keeps a limited history. |

Adjudicator never infers "never signed in" from missing data. A guest with unknown sign-in is never treated as stale. See [graph-permissions.md](graph-permissions.md) and [identity.md](identity.md).
