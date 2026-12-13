# ADR 0019: Microsoft Tenant Configuration Management (TCM) as a witness

- Status: accepted
- Date: 2026-12-13

## Context

Microsoft's Tenant Configuration Management APIs (Graph v1.0, `/admin/configurationManagement`) let a tenant define **configuration monitors**: a baseline of resources (Conditional Access policies, authentication method policies, Exchange settings and more), checked every six hours, with every difference reported as a **configuration drift**. Facts checked on Microsoft Learn on 2026-12-12:

- [configurationMonitor](https://learn.microsoft.com/graph/api/resources/configurationmonitor): up to 30 monitors per tenant; runs every 6 hours; changing a monitor's baseline **deletes all of that monitor's drifts and results**.
- [configurationDrift](https://learn.microsoft.com/graph/api/resources/configurationdrift): `status` is `active` or `fixed`; `driftedProperties` carries `propertyName`, `currentValue` and `desiredValue`; a fixed drift is **deleted 30 days after it was resolved**.
- [configurationMonitoringResult](https://learn.microsoft.com/graph/api/resources/configurationmonitoringresult): one per run, with `runStatus` and `driftsCount`; kept for 7 days.
- Every read needs `ConfigurationMonitoring.Read.All` (application or delegated). Using the APIs also needs the TCM service principal added to the tenant.

So Microsoft's own record of drift is short-lived by design: precisely what an auditor asks about ("was MFA enforcement ever off this quarter?") is gone a month later, or the moment someone edits the baseline.

## Decision

- **`adj collect tcm`** reads monitors (with baselines), recent monitoring results and drifts, read-only (GET only, tested), and stores the raw collection as an artifact like any import. Sign-in is by certificate or device code, as for identity snapshots. A section that can't be read is recorded as missing with the permission it needs; a 401/403 on monitors stops with `ConfigurationMonitoring.Read.All` named.
- **Parser `tcm-1`** gives one check result per baselined resource type, `tcm:<resourceType>`: **fail** if an active monitor reports an active drift; **error** if that monitor's latest run failed; **pass** if it's baselined with no active drift; **skipped** if only inactive monitors cover it. The detail names the drifted properties with current and desired values (redacted like every other detail).
- **Adjudicator keeps every drift for good** (`config_drifts`): first seen, last seen, end, and how it ended. `fixed` when Microsoft reports it fixed; `gone` when it stops being reported without a fix, with the reason ("the monitor's baseline changed" when the baseline fingerprint changed, otherwise "it is no longer reported"). Each transition, and each baseline change, is a ledger entry (`tcm.drift_opened`, `tcm.drift_resolved`, `tcm.drift_gone`, `tcm.baseline_changed`). A collection whose drifts section is missing never marks drifts gone. An import older than the last one recorded doesn't move the record backwards.
- **TCM is an optional source** (as Prowler is, ADR 0017): its mappings count toward a control only for tenants that have collected from TCM. Curated mappings ship for NIST CSF 2.0 only (8 rows since v2 M5; the older `microsoft.aad.*` spelling is normalised on import, ADR 0021); others can be added in the mapping editor. Since v2 M5 a TCM check counts only once it has reported a result for the tenant.
- **Web:** a "Drift" page in the Evidence group lists active, no-longer-reported and fixed drifts, and the monitors with their last baseline change.

## Consequences

- One new table pair and migration (`0009_tcm`); `tcm` joins the tool constraints.
- Setting up the TCM service principal and granting the permission is Daniel's step (`docs/tcm.md`), listed under "Waiting on Daniel". Everything is built and tested against fictional recorded responses (`fixtures/harbourline-tcm/`).
- Collection is periodic, so a drift opened and fixed between two collections is never seen. `docs/tcm.md` says to collect at least daily (TCM's own cadence is 6 hours) and the drift page says what it covers.
