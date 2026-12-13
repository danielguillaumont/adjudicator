# Adjudicator v4 plan: "Blood Oath" (identity governance)

v1 to v3 made Adjudicator's evidence complete, multi-witness and independently provable. Excommunicado (access reviews) has stayed where v1.1 left it: a reviewer keeps or revokes each grant, one grant at a time, with every grant weighted the same. v4 turns it into identity governance an auditor would recognise: it knows which identities can become a Global Administrator and how, it treats apps and service principals as identities with their own risk, it ranks what a reviewer should look at first, it encodes separation-of-duties rules, and it can show that the reviews themselves were done with care.

All of it is read-only analysis of the identity snapshots Adjudicator already collects. No new Graph permissions; no writes.

## Where v3 is weak

| # | Weakness | Why it matters |
|---|---|---|
| W1 | **Flat grants.** A campaign lists grants (role, group, app permission) one by one. It doesn't know that being an owner of a role-assignable group, or an owner of an app holding `RoleManagement.ReadWrite.Directory`, is as good as being a Global Administrator. | Attackers take the indirect routes; a review that only sees direct roles passes the riskiest access. |
| W2 | **Apps are second-class.** Service principals appear as principals, but their own risk (high-impact application permissions, secrets instead of certificates, expired or long-lived credentials, no owner, federated credentials, unused) isn't assessed. | Workload identities now outnumber people in most tenants and are the usual persistence route after a compromise. |
| W3 | **Every grant weighs the same.** The reviewer queue is in an arbitrary order. A guest with standing Global Administrator sits next to a member of the "All staff" group. | Reviewers tire; the riskiest items should come first and say why. |
| W4 | **No separation-of-duties rules.** Toxic combinations (for example, someone who can both create apps and grant them consent) are found only if a reviewer happens to notice. | SoD is a standard audit expectation (SOC 2 CC6, ISO 27001 A.5.3). |
| W5 | **Reviews prove they happened, not that they were real.** A reviewer who keeps 300 grants in 90 seconds produces the same evidence as a careful one. | Auditors increasingly ask for evidence of review quality, and "rubber-stamping" is the standard criticism of access reviews. |
| W6 | **Small fixtures.** The fictional identity fixture has tens of users. Ranking, paths and review screens are untested at the size of a real small-to-mid tenant. | Performance and usability claims need a realistic size. |

## Competition re-check (2026-12-13)

| Tool | What it does now | Effect on v4 |
|---|---|---|
| **BloodHound CE** (SpecterOps; v8, July 2025) | Open-source attack-path graph for AD and Entra ID; v8 added PIM roles and OpenGraph for other platforms. Aimed at testers and researchers; the continuous, defender-oriented product is the commercial Enterprise edition. ([v8 launch](https://specterops.io/blog/2025/07/29/bloodhound-community-edition-v8-launches-with-opengraph/), [CE vs Enterprise](https://specterops.io/bloodhound-community-edition/)) | Don't rebuild a general attack-path engine. Adjudicator's angle: a small, deterministic tier-0 path report computed from its own ledgered snapshots, explained in plain language, feeding reviews and evidence. Cite BloodHound for deeper analysis. |
| **EntraFalcon** (Compass Security; April 2025, findings report beta March 2026) | PowerShell enumeration of Entra objects and privileged assignments, 60+ checks, an HTML findings report. ([introduction](https://blog.compass-security.com/2025/04/introducing-entrafalcon-a-tool-to-enumerate-entra-id-objects-and-assignments/), [findings report](https://blog.compass-security.com/2026/03/from-enumeration-to-findings-the-security-findings-report-in-entrafalcon/)) | Point-in-time assessment, not reviews or evidence over time. Its finding categories (privileged apps owned by non-tier-0 identities, privileged unprotected groups, foreign apps with privileged API permissions) are good tests of W1 and W2 coverage. |
| **QAZPT** (Quarkslab; April 2026) | Open-source effective-permission computation and graph for Entra apps, across app roles, delegated permissions and inheritance. ([Quarkslab](https://blog.quarkslab.com/auditing-application-permissions-in-microsoft-entra-id-hidden-risks-pitfalls-and-quarkslabs-qazpt-tool.html)) | Confirms the App Registration vs Service Principal split (credentials on the app, authorisation on the SP) must be modelled for W2. |
| **Microsoft Entra ID Governance access reviews** | Need Entra ID P2 or ID Governance licences; reviews of service principals additionally need Workload ID Premium. ([licensing](https://learn.microsoft.com/en-us/entra/id-governance/licensing-fundamentals), [training module](https://learn.microsoft.com/en-us/training/modules/manage-security-controls-identity-access/49-configure-role-management-access-reviews-microsoft-entra-id-governance)) | Excommunicado's open lane remains: reviews without P2, and workload identities without Workload ID Premium. |
| **Microsoft Entra Permissions Management** | Retired; support ended 1 November 2025. Microsoft points customers to Delinea. ([announcement](https://techcommunity.microsoft.com/blog/microsoft-entra-blog/-/4399382), [update](https://techcommunity.microsoft.com/blog/microsoft-entra-blog/-/4462424)) | One fewer first-party option for permission risk; nothing in v4 depends on it. |

## v4 milestones

Each milestone is one branch with tests, merged when CI is green.

### M0. Plan and a 2,000-user fictional tenant (W6)
- This plan.
- A generated fictional tenant fixture ("Pemberton Logistics (fictional)", `pemberton.example`): about 2,000 users and guests, 300 groups (some role-assignable, some nested), 150 service principals and app registrations with realistic permission and credential mixes, directory roles active and PIM-eligible, and a set of deliberately planted tier-0 paths and toxic combinations with their expected findings written down. Deterministic from a seed; replayed through the real identity collector like the existing fixture.

### M1. Workload identities (W2)
- A pure assessment per service principal and app registration: permission tier from a curated, sourced list of high-impact Microsoft Graph application permissions (`RoleManagement.ReadWrite.Directory`, `AppRoleAssignment.ReadWrite.All`, `Application.ReadWrite.All`, `Directory.ReadWrite.All`, `Mail.ReadWrite`, ...), owners (none, or not tier-0), credentials (secrets vs certificates, expired, long-lived, federated credentials), first-party vs third-party (foreign tenant), and last sign-in only where the licence provides it (otherwise unknown, never "unused").
- A Workload identities screen and the data in writs and OSCAL observations.

### M2. Paths to tier-0 (W1)
- A deterministic graph from one snapshot: who holds, or can obtain, a tier-0 role (Global Administrator, Privileged Role Administrator, Privileged Authentication Administrator, and roles with equivalent effect), through: active and PIM-eligible assignment, membership or ownership of role-assignable groups, ownership of apps or service principals that hold tier-0-equivalent application permissions, and application permissions that grant roles. Each path is a list of steps with plain-English reasons and the Graph objects behind them.
- A Paths screen (graph and list), CSV/JSON export, and path findings fed into reviews ("this grant is on a path to Global Administrator").
- Tested on hand-built scenarios with known paths, including cycles and nested groups.

### M3. Separation-of-duties rules as data (W4)
- Rules in TOML (`catalogs/sod/`), each with an ID, a plain-English title, the combination (roles, groups, app permissions), why it's toxic with a source, and an `expect` block of fictional holders that must and must not match. `adj sod test`.
- Matches become findings in campaigns and evidence for SOC 2 CC6 and ISO 27001 A.5.3 (IDs only, per licensing rules).

### M4. Risk-ranked reviews (W3)
- A deterministic, explained risk score per grant (not a percentage of anything): privilege tier, path to tier-0, standing vs eligible, guest, inactivity (where known), owner missing, credential problems for apps, SoD match. Each point has a named reason.
- The reviewer queue sorts by it; reviewer sheets carry it; the score's rules are documented and unit-tested.
- A labelled set of fictional recommendations in the M0 fixture, with measured precision and recall published in the docs.

### M5. Review-quality evidence (W5)
- Per reviewer and campaign: decisions per minute, share kept, items decided in bursts, and a **rubber-stamp** flag with the rule that fired (for example, every item kept, under N seconds each). Never automatic punishment; it's evidence and a prompt.
- Reviewer history per principal ("kept by the same reviewer four quarters running"), delegation and reminders, all ledgered.
- Included in writs as review-quality evidence.

## v4 bars (all must pass before v4.0.0)

- The 2,000-user fixture imports, snapshots, ranks and renders within documented times on the laptop-sized benchmark.
- Every planted tier-0 path and SoD combination in the fixture is found, and nothing else is reported as tier-0 (tests).
- Risk-ranking precision and recall on the labelled set are measured and published.
- Every SoD rule has passing `expect` tests.
- No new Graph permission is needed; collection stays read-only (test that the collector's permission list is unchanged).
- README, site, demo and screenshots show paths to tier-0 and the risk-ranked queue.

## Out of scope for v4

- Writing to the tenant beyond what v1.1's guarded remediation already does.
- A general-purpose attack-path engine or Azure resource (ARM) paths: use BloodHound.
- Machine-learning risk models; scores stay deterministic and explained.
- Entitlement management (access packages) and lifecycle workflows.
