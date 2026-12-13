# Microsoft TCM: configuration drift

Microsoft's Tenant Configuration Management (TCM) checks your Microsoft 365 configuration against baselines you define (up to 30 monitors, every 6 hours) and reports each difference as a drift. Microsoft deletes a fixed drift 30 days after it's resolved, and deletes all of a monitor's drifts when you change its baseline. Adjudicator collects TCM regularly and **keeps every drift for good**, in the ledger, so you can still answer "was this ever off during the period?" months later.

Collection is read-only. Nothing is created or changed in your tenant by Adjudicator.

## What you get

- A **Drift** page (Evidence → Drift): drifts that are active, no longer reported (with the reason, for example a baseline change) and fixed, each with the properties that differed, current and expected values, and when it started and ended.
- One check result per baselined resource type (`tcm:microsoft.entra.conditionalaccesspolicy`, for example): failing while a drift is active, passing otherwise. Mapped checks feed dockets and writs. TCM counts toward a control only once the tenant has a TCM collection.
- Ledger entries for every drift opened, fixed or gone, and every baseline change.

## Setup (Daniel's step, once per tenant)

You need a tenant admin who can grant admin consent. Follow Microsoft's guide to [set up authentication for TCM](https://learn.microsoft.com/graph/utcm-authentication-setup) (checked 2026-12-12):

1. **Add the TCM service principal** to the tenant. In PowerShell 7 with the Microsoft Graph module:

   ```powershell
   Connect-MgGraph -Scopes "Application.ReadWrite.All"
   New-MgServicePrincipal -AppId "03b07b79-c5bc-4b5e-9bfa-13acf4a99998"
   ```

   Microsoft's guide also says the **M365 Admin Services** service principal (app ID `6b91db1b-f05b-405a-a0b2-e3f60b28d645`) must exist in the tenant; create it the same way if `Get-MgServicePrincipal -Filter "appId eq '6b91db1b-f05b-405a-a0b2-e3f60b28d645'"` returns nothing. Check both app IDs against the guide before running.
2. **Give the TCM service principal what it needs to read the workloads you monitor**, as Microsoft's per-workload pages list (for Entra resources, the Security Reader role is enough to read). TCM uses these, not Adjudicator.
3. **Create monitors and baselines** in TCM (Graph or the Microsoft guide's samples). Adjudicator only reads them.
4. **Grant Adjudicator's reader app `ConfigurationMonitoring.Read.All`** (application permission, admin consent), the same app registration you use for identity snapshots (`docs/graph-permissions.md`).

## Collecting

```powershell
# Certificate (unattended)
adj collect tcm --tenant harbourline.example --client-id <app id> --certificate C:\path\reader.pem
# Device code (interactive, your own account needs ConfigurationMonitoring.Read.All)
adj collect tcm --tenant harbourline.example --device-code
```

bash is the same. Add `--save tcm.json` to keep a copy of the raw collection; it imports later with `adj import tcm tcm.json` or the Import page.

Collect **at least daily**: a drift that opens and is fixed between two collections is never seen. TCM's own cadence is 6 hours, and keeps run results for 7 days.

## Limits and what they mean

| Microsoft's limit | What Adjudicator does |
| --- | --- |
| A fixed drift is deleted 30 days after it's resolved | The drift stays in Adjudicator as **Fixed**, with its dates. |
| Changing a baseline deletes that monitor's drifts | The baseline change is ledgered; open drifts become **No longer reported** with the reason "the monitor's baseline changed". |
| 30 monitors per tenant, 6-hour runs | Nothing to configure; every monitor is collected. |
| A section can't be read | Recorded as missing with the permission it needs. Drifts are never marked gone from a collection without the drifts section. |

The fictional demo (`fixtures/harbourline-tcm/`) shows all three endings: an MFA policy drift opened and fixed in two days (then deleted by Microsoft, kept here), and a legacy-auth exclusion drift that disappeared when the baseline was edited.
