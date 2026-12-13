# Adjudicator v5 plan: "Rules of the Table" (your own checks, as data)

v1 to v4 made Adjudicator's evidence complete, independently provable, and able to govern identities. Everything it judges still comes from somebody else's checks: Maester, ScubaGear and Prowler decide what is tested, and Adjudicator maps and records the outcome. v5 lets a tenant state its own rules as data, collects the Microsoft 365 configuration the scanners only sample (Conditional Access, authentication methods, Secure Score), and moves the configuration that decides a status (mappings, exceptions, freshness windows, rules) into a Git repository, so the change history is itself evidence.

Collection stays read-only. v5 adds three read permissions (below); granting them is Daniel's step, and everything is built and tested against fictional recorded responses first.

## Where v4 is weak

| # | Weakness | Why it matters |
|---|---|---|
| W1 | **Only other people's checks.** A rule like "break-glass accounts are excluded from every Conditional Access policy" or "no guest is in a Finance group" needs a custom Maester (Pester) test, written in PowerShell, whose result arrives as one more scanner row. Separation-of-duties rules (v4) are the only rules Adjudicator evaluates itself. | Every organisation has rules no baseline anticipated; they should be readable, testable and judged against the same ledgered data as everything else. |
| W2 | **Conditional Access is seen second-hand.** Scanners report pass or fail for their own CA tests; Adjudicator never holds the policies themselves, so it can't show what changed between two days, or prove what a policy said on the day of an incident. | CA is the core of Microsoft 365 access control, and "show me the policy as it was" is a common audit and incident question. |
| W3 | **Secure Score and authentication methods are missing.** Microsoft keeps 90 days of Secure Score history; the authentication methods policy (which methods are allowed, for whom) isn't collected at all. | Trend evidence older than 90 days disappears; the methods policy decides whether "MFA" means phishing-resistant MFA. |
| W4 | **Configuration lives in the database.** Mappings, exceptions, freshness windows and rules are changed in the UI. The ledger records each change, but there is no review before it happens. | Auditors ask for change-management evidence: who proposed a change, who approved it, and when. Teams already have that in pull requests. |
| W5 | **Policy documents don't age.** Documents can be attached as evidence, but a policy with an annual review date doesn't go stale when the date passes. | "Policies are reviewed at least annually" is a control in SOC 2 (CC5.3, IDs only) and ISO 27001 (5.1, IDs only); today the owner has to remember. |

## Competition re-check (2026-12-13)

| Tool | What it does now | Effect on v5 |
|---|---|---|
| **Maester custom tests** | Custom tests are Pester (PowerShell) files that run inside Maester and appear in its report; Microsoft and Maester maintainers presented live authoring of custom identity tests at HIPConf 2026. ([custom tests intro](https://devclate.github.io/Custom-Maester-Tests/docs/intro), [HIPConf 2026 session](https://semperis.swoogo.com/hipconf26/session/4108205/beyond-baselines-building-custom-identity-security-tests-with-maester-and-powershell)) | Keep importing Maester, custom tests included. Adjudicator's checks are the declarative complement: no code execution, evaluated over ledgered snapshots, each with `expect` cases, so a reviewer who doesn't write PowerShell can read and test them. |
| **Microsoft Zero Trust Assessment** | Open-source PowerShell assessment of hundreds of Entra and Intune settings against NIST, CISA, CIS and Microsoft's own baselines; public preview from November 2025, v2 since, and in 2026 new pillars for infrastructure, security operations and AI. ([overview](https://learn.microsoft.com/security/zero-trust/assessment/overview), [announcement](https://techcommunity.microsoft.com/t5/microsoft-security-community/the-microsoft-zero-trust-assessment-helping-you-operationalize/ba-p/4468729), [site](https://microsoft.github.io/zerotrustassessment/)) | A strong point-in-time assessment and a likely future import source (v8 integrations). Not evidence over time; nothing in v5 depends on it. |
| **ConditionalAccessIQ** (community module) | Keeps JSON snapshots of each CA policy version and produces side-by-side HTML diffs and a change timeline. ([write-up](https://thetolkienblackguy.substack.com/p/conditionalaccessiq-module-enhancing)) | Confirms demand for CA history and diffs. Adjudicator's difference: the snapshots are signed and chained in the ledger, diffs are plain English, and CA rules can be checked (W1). |
| **idPowerToys CA Documenter** | Generates PowerPoint documentation of CA policies. ([Office 365 for IT Pros](https://office365itpros.com/2023/03/16/idpowertoys-ca-documentation/), [repo](https://github.com/merill/idPowerToys/)) | Documentation, not evidence or change history. A human-readable rendering of each policy is still worth having on the CA screen and in writs. |
| **CISO Assistant** (intuitem, open source) | A general GRC platform: frameworks, risks, policies, documents and evidence management. ([Help Net Security, January 2026](https://www.helpnetsecurity.com/2026/01/14/ciso-assistant-open-source-cybersecurity-management-grc/), [README](https://cdn.jsdelivr.net/gh/intuitem/ciso-assistant-community@main/README.md)) | Don't become a GRC suite (risk registers, third-party risk). Adjudicator's policy documents stay narrow: owner, cadence, staleness, evidence. |

### Microsoft Graph facts (checked against Microsoft's documentation, 2026-12-13)

- **Conditional Access policies:** `GET /identity/conditionalAccess/policies`, least-privileged permission **`Policy.Read.All`** (delegated and application). ([List policies](https://learn.microsoft.com/graph/api/conditionalaccessroot-list-policies))
- **Authentication methods policy:** `GET /policies/authenticationMethodsPolicy`, least-privileged **`Policy.Read.AuthenticationMethod`** (v1.0; `Policy.Read.All` also works). ([Get authenticationMethodsPolicy](https://learn.microsoft.com/en-us/graph/api/authenticationmethodspolicy-get?view=graph-rest-1.0))
- **Secure Score:** `GET /security/secureScores`, least-privileged **`SecurityEvents.Read.All`**; Microsoft holds 90 days by default, one object per day. ([List secureScores](https://learn.microsoft.com/en-us/graph/api/security-list-securescores), [secureScore](https://learn.microsoft.com/graph/api/resources/securescore))

Each new permission is read-only, listed in `docs/graph-permissions.md` with why, and the permission-pinning test (v4 bar) is updated in the same milestone with the reason. Data a missing permission would have provided shows as **unknown**, as today.

## v5 milestones

Each milestone is one branch with tests, merged when CI is green.

### M0. Plan and checks as data (W1)
- This plan.
- **Custom checks** in TOML (`catalogs/checks/` built in, `<data dir>/checks/` for the tenant's own): a target (identity snapshot principals or grants, a CA policy, a scanner result), a fixed set of operators (equals, in, contains, matches a plain glob, count of, every, none), no code execution and no network, a plain-English title and why, control mappings, and an `expect` block of fictional records that must pass and must fail.
- `adj checks test` and `adj checks run`; a run's results are ledgered as a run from the tool `adjudicator-checks`, so they map to controls, go stale and appear in writs exactly like a scanner's.
- Built-in examples written from scratch (no vendor text): break-glass accounts hold Global Administrator, no guest holds a directory role, every app with a tier-0 permission has an owner.

### M1. Conditional Access snapshots and diffs (W2)
- Read-only collection of CA policies (`Policy.Read.All`), named locations and authentication strengths they refer to, stored redacted like identity snapshots (user, group and location IDs tokenised) and ledgered.
- **Plain-English rendering** of each policy ("Requires MFA for all users except Break-glass accounts, for all cloud apps, from any location") and a **diff** between any two snapshots ("Policy 'Block legacy auth' changed from On to Report-only on 2 October"). Golden tests on fictional policies, including the rendering of every condition and grant type the API documents.
- Custom checks can target CA policies (M0): "break-glass accounts are excluded from every enabled policy" ships as an example.
- A Conditional Access screen, a writ section, and a fictional CA fixture for both demo tenants.

### M2. Authentication methods policy and Secure Score history (W3)
- Read-only collection of the authentication methods policy (`Policy.Read.AuthenticationMethod`) with a diff, and checks such as "SMS is disabled" or "phishing-resistant methods are enabled for administrators".
- Daily Secure Score (`SecurityEvents.Read.All`), kept beyond Microsoft's 90 days. Shown as **Microsoft's** points ("Microsoft Secure Score: 412 of 610 points"), never as an Adjudicator status or a percentage of compliance, with per-control history as trend evidence.

### M3. Evidence as code (W4)
- A policy repository layout: mappings, exceptions (with expiry), freshness windows, custom checks and separation-of-duties rules as reviewed text files.
- `adj policy plan --repo PATH` (what would change, nothing applied) and `adj policy sync --repo PATH` (apply), each sync ledgered with the repository's commit hash and author; changes made in the UI meanwhile show as drift from the repository.
- Writs carry the policy repository's commit history for the period (hashes, authors, messages), so change control comes with the evidence. Daniel's step: nothing; works on any local Git clone.

### M4. Policy documents with review cadences (W5)
- Policy documents (title, owner, version, review cadence, last reviewed), attached as evidence to controls. A document past its review date goes **Stale** with the reason, like evidence; a review is a ledgered ruling.
- Reminders through the existing alert channels (Teams, webhook) for documents due in 30 days or overdue.

## v5 bars (all must pass before v5.0.0)

- Every built-in and sample custom check has passing `expect` tests (`adj checks test` in the suite), and so does every separation-of-duties rule.
- CA rendering and diff golden tests cover every condition and control type in Microsoft's documented schema; a fixture with known changes produces exactly the expected diff lines.
- The three new permissions are documented, read-only and pinned by a test; nothing else is added.
- `adj policy sync` round trip: repository → database → export equals the repository, and a UI change shows as drift.
- A Secure Score older than 90 days is still shown, with Microsoft's own number, never an Adjudicator status.
- README, site, demo and screenshots show custom checks, a CA diff and policy documents.

## Out of scope for v5

- Changing Conditional Access or any other tenant setting: v5 reads and judges only.
- Arbitrary code in checks (no scripts, no expressions with side effects, no network).
- A general GRC suite: risk registers, third-party risk, questionnaires (see CISO Assistant).
- Intune and Defender configuration beyond Secure Score (later integrations, v8).
