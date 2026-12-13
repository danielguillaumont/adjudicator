# ADR 0036: Authentication methods policy and Secure Score history

- Status: accepted
- Date: 2026-12-13

## Context

v5 plan, W3 and M2. Which sign-in methods a tenant allows (SMS? passkeys? for whom?) is evidence auditors ask for, and Adjudicator only saw it indirectly through scanner tests. Microsoft Secure Score is the number many owners already watch, but Microsoft keeps only 90 days of it, so last year's score is gone unless someone kept it.

## Decision

- **Two read-only collectors, each its own command and permission.**
  - `adj collect auth-methods`: `GET /policies/authenticationMethodsPolicy`, Microsoft Graph v1.0. **`Policy.Read.AuthenticationMethod`** is the least-privileged permission, delegated and application ([Get authenticationMethodsPolicy](https://learn.microsoft.com/en-us/graph/api/authenticationmethodspolicy-get?view=graph-rest-1.0), checked 2026-12-13).
  - `adj collect secure-score`: `GET /security/secureScores?$top=90`. **`SecurityEvents.Read.All`** is the least-privileged permission ([List secureScores](https://learn.microsoft.com/en-us/graph/api/security-list-securescores), checked 2026-12-13). Microsoft returns one object per day and keeps 90 days.
  - A 403 stops the command with a message that names the missing permission. A test pins both permissions and that they're documented.
- **Built from the documented schema** (checked 2026-12-13): `authenticationMethodConfigurations` with `id`, `state` and `includeTargets`/`excludeTargets` ([authenticationMethodsPolicy](https://learn.microsoft.com/en-us/graph/api/resources/authenticationmethodspolicy?view=graph-rest-1.0)), and `policyMigrationState`; `secureScore` with `createdDateTime`, `currentScore`, `maxScore`, `activeUserCount` and `controlScores` ([secureScore](https://learn.microsoft.com/en-us/graph/api/resources/securescore)). **Assumption:** a method ID Adjudicator doesn't know is shown by its ID and never dropped; when a method's targets aren't reported, "who for" is unknown, not "all users".
- **Methods are stored like Conditional Access** (ADR 0035): resolved, redacted, content-addressed, ledgered as `auth_methods.snapshot` with the change count, and identical collections store nothing. `posture.diff_methods` gives a line per change ("SMS: on → off", "Passkeys (FIDO2): now includes all users").
- **Secure Score is kept day by day, beyond Microsoft's 90 days.** Each new day is stored once, scores as exact decimal strings (canonical JSON has no floats), and ledgered as one `secure_score.recorded` entry per collection with the days added. A day already kept is never changed, even if Microsoft later reports it differently.
- **Microsoft's number, not ours.** Shown as "Microsoft Secure Score: 405.25 of 612 points". It never sets a control's status and is never turned into a percentage (CLAUDE.md: no percentage scores).
- **Checks can target `auth_methods`** (ADR 0034). One built-in: CHK-AM-01, SMS and voice call switched off (NIST CSF PR.AA-03, ISO 27001 8.5 by ID).
- **Where it shows:** a **Sign-in methods** screen, `GET /api/posture`, and `configuration/authentication-and-secure-score.json` plus a summary section in writs (the methods at the end of the period, every change within it, and the period's score days).

## Consequences

- The demo tenant has 150 days of score (July to November), more than Microsoft itself would still hold, with the 1 October dip visible, and SMS switched off on 30 October.
- Granting the two permissions is Daniel's step; everything was built and tested on fictional recorded responses.
