# Statuses

Adjudicator never shows a percentage score. Every status is named and comes with a reason. The only number shown as a share is **measured period coverage** ("Satisfied on 84 of 90 days"), counted from real runs.

## Days without a run are unknown

If no run covers a day, that day is **Unknown**. It is never counted as passing, and it is never interpolated from the days around it.

## Control status

Computed for one tenant, one control and one point in time, using **approved** mappings only.

| Status | Rule |
| --- | --- |
| **Excepted** | An unexpired exception exists for the control. Takes precedence over everything below. |
| **Failing** | The latest result of any mapped check is `fail`. |
| **Partial** | No `fail`, but at least one latest result is `warn`, `manual` or `error`, or some mapped checks have no result yet. |
| **Satisfied** | Every mapped check's latest result is `pass` or `not_applicable`. |
| **No evidence** | No mapped check has any result, and no manual evidence exists. |
| **Stale** | An overlay on any status above: the latest result is older than the control's freshness window (default 7 days). |

Check outcomes come from the tools as `pass`, `fail`, `warn`, `manual`, `skipped`, `error` or `not_applicable`. A `skipped` result counts as "no result" for that check.

## Rulings (attestations)

A ruling records a person's decision on a control (`effective`, `ineffective`, `not_applicable`) with a note. It stores a fingerprint of the evidence at the time.

| Status | Rule |
| --- | --- |
| **Current** | The evidence fingerprint is unchanged and the ruling is within its freshness window (default 90 days). |
| **Stale** | The evidence changed since the ruling (the UI names the check and the change) or the ruling is older than its freshness window. |

## Access reviews (Excommunicado)

| Status | Rule |
| --- | --- |
| **Unreviewed** | The access grant appeared after the last completed campaign that covered its scope. |
| **Current** | The grant was reviewed and has not changed since. |
| **Stale** | The grant was reviewed, but the underlying assignment changed afterwards. |

## Unknown data from Microsoft Graph

Some data needs a premium licence (sign-in activity, PIM). When it is not available, Adjudicator shows **Unknown** with the reason. It never infers "never signed in" from missing data.
