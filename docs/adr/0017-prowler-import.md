# ADR 0017: Importing Prowler (Microsoft 365) results

- Status: accepted
- Date: 2026-12-12

## Context

Prowler (Apache-2.0) checks Microsoft 365 against CIS Microsoft 365 Foundations and other frameworks, and many teams already run it across their clouds. Its JSON output is OCSF Detection Findings: a JSON array with **one finding per check per resource**. Adjudicator stores one result per check per run.

The shape was taken from Prowler's own writer, `prowler/lib/outputs/ocsf/ocsf.py` (checked 2026-12-12 at Prowler 5.56.0), and Prowler's reporting docs:

| Field | Meaning |
| --- | --- |
| `metadata.event_code` | the check ID |
| `status_code` | `PASS`, `FAIL` or `MANUAL` |
| `status` / `status_id` | `New` (1), or `Suppressed` (3) when the finding is muted |
| `status_detail` | the human-readable result |
| `unmapped.compliance` | framework → requirement IDs, e.g. `{"CIS-7.0": ["1.1.1"]}` |
| `cloud.provider`, `cloud.account`, `cloud.org` | provider (`m365`), tenant domain, tenant ID and name |
| `time_dt` / `time` | when the check ran |

## Decision

- New parser `prowler-ocsf-1`, check refs `prowler:<check_id>`, tool `prowler` (migration 0008 widens the tool check constraints).
- **Roll-up per check:** any unmuted FAIL → `fail`; else any unmuted MANUAL → `manual`; else unmuted PASS → `pass`; only unknown status codes → `error`. The details say how many resources were checked and list up to five failing details.
- **Muted findings** are the owner's choice not to evaluate, like ScubaGear's `OmitPolicy`. A check whose findings are all muted is `skipped` with `override = omitted` and `original_outcome` set to the worst muted result. Muted findings never count towards a pass.
- Only the Microsoft 365 provider is accepted; others are refused with the provider's name.
- **CIS mappings:** `scripts/catalogs/write_prowler_cis_mappings.py` reads Prowler's `cis_7.0_m365.json` and writes `catalogs/mappings/prowler-cis-m365.yaml`: Prowler check → CIS recommendation ID, limited to the recommendations in `catalogs/cis-m365.yaml`. Only IDs are used; no CIS text is read or written.
- The collector script gains `-Tool Prowler` and `-Tool All`. It runs `prowler m365 <sign-in arguments> -M json-ocsf -o <folder>`, treats exit code 3 (checks failed) as normal, and uploads the new `.ocsf.json` file.

## Consequences

- A run's result count for Prowler is a count of checks, not of findings. The per-resource counts are kept in each result's attributes.
- Prowler's tenant name comes from `cloud.org.name`; when the file has none, the tenant is matched by ID or domain as with the other tools.
- A future change to the roll-up rules means a new parser version; stored runs keep `prowler-ocsf-1` and can be re-parsed from their artifacts.
