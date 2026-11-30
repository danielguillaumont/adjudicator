# Threat model

This covers what v1.0 ships: imports, the ledger and its signing key, rulings and exceptions, manual evidence, and writs. Later releases add Microsoft Graph collection, access-review remediation, ingest tokens, webhooks, an AI provider and an MCP server. Each one extends this document when it lands.

## What we protect

| Asset | Why it matters |
| --- | --- |
| **The ledger** (evidence history) | It is the proof. If someone can rewrite it without being detected, every status, ruling and writ is worthless. |
| **The signing key** (`data/keys/ledger-ed25519.pem`) | Whoever holds it can sign a rewritten history or a fake writ. |
| **Tenant data in check details** | User names, emails, object IDs and IP addresses from a real tenant. |
| **Raw tool output** (`data/artifacts/`) | The original files, unredacted. |
| **Licensed framework text** | CIS, ISO and SOC 2 text that an owner attached locally. Their licences don't allow redistribution. |
| **Graph credentials** (v1.1) | The reader app's certificate, or a device-code token. Both are read-only, but they can read the whole directory. |
| **Identity snapshots** (v1.1) | Every user, guest, role, group and app permission in a tenant. The raw snapshot holds real names. |
| **Access review decisions** (v1.1) | Who decided to keep or revoke which access, and why. Auditors rely on them. |
| **The review-sheet secret** (`data/keys/review-sheets.key`) | Whoever holds it can forge rows on an offline reviewer sheet. |
| **The remediation app's credentials** (v1.1, optional) | A certificate or token that can remove roles, memberships and app permissions. Off unless `ADJ_ENABLE_REMEDIATION=1`. |
| **The revocation script** (v1.1) | It holds real object IDs, so it can run. Whoever runs it changes the tenant with their own sign-in. |

## Trust boundaries

1. **Browser ↔ web app ↔ API.** Everything binds to `127.0.0.1`, including the Docker ports. The API accepts only the hosts it's configured for (`TrustedHostMiddleware`). Every write needs the `X-Adjudicator-Client` header, so a page on another site can't send writes without a CORS preflight, and CORS allows no other origin.
2. **Uploaded files.** ScubaGear and Maester output, and PDF or PNG evidence. These are untrusted input.
3. **The data folder and the database.** Anyone with file-system or database access is outside what the app can stop. The ledger is designed so that their changes are **detected**, not prevented.
4. **The writ, once it leaves.** An auditor receives a zip and has to be able to trust it without trusting us.
5. **Microsoft Graph** (v1.1). Responses are untrusted input. The reader never acts on the tenant. Only remediation can, through a script the owner runs, or the CLI behind a feature flag with a separate app.

## STRIDE

| Threat | Where | Mitigation | Tested by |
| --- | --- | --- | --- |
| **Spoofing:** a fake writ signed with another key | Writs | `verify.py --key-id` pins the owner's key, and the key ID is shared separately (`adj ledger key`). The docs tell auditors to use their own copy of `verify.py`. | `test_writ.py::test_a_resigned_writ_is_caught_by_the_key_id` |
| **Spoofing:** a cross-site request that writes | API | No CORS origin is allowed. The custom client header triggers a preflight, and the API listens on loopback only. | `test_frameworks.py::test_writes_need_the_client_header` |
| **Tampering:** a ledger row is edited, reordered or deleted in the middle | Database | Each entry hashes the previous one and is Ed25519-signed. `adj ledger verify` and every writ export re-check the whole chain. No code path updates or deletes ledger rows. | `test_ledger.py` (edits a copy and checks that verification fails) |
| **Tampering:** the newest entries are truncated | Database | Nothing links forward to the newest entries, so truncation can't be seen from the chain alone. Keep the head printed by `adj ledger verify`, or export writs; each export records the head it covered. | `docs/ledger.md` |
| **Tampering:** a file inside a writ is edited, added or removed | Writs | The manifest lists every file's SHA-256 and is signed. Indexes are cross-checked against the ledger entries. | `test_writ.py::test_changing_any_file_fails_and_names_it` |
| **Tampering:** a raw artifact is swapped on disk | Data folder | The artifact's SHA-256 is in the ledger, and `adj ledger verify` re-hashes every artifact. | `test_ledger.py` |
| **Repudiation:** "I never made that ruling" | Rulings, exceptions | Each one is ledgered with its actor, time and the hash of its note. Corrections are new entries, so nothing is edited in place. | `test_dockets.py` |
| **Information disclosure:** tenant identities in the UI or exports | Check details | Redacted on import into stable salted tokens (`details_redacted`). Raw output is never rendered. Writs redact notes too, and include raw output only with an explicit opt-in and a warning. | `test_redaction.py`, `test_writ.py::test_notes_are_redacted_by_default` |
| **Information disclosure:** the signing key leaks | Keys | Generated locally with permissions 0600, never logged, and never in an export (only the public key is). `data/` is git-ignored. | `test_ledger.py` (key permissions) |
| **Information disclosure:** licensed text is redistributed | Catalogs | Only NIST CSF 2.0 and CISA SCuBA ship text. Owner-attached text stays local and is never included in writs. | `test_catalogs.py` (IDs-only catalogs carry no text) |
| **Denial of service:** huge or deeply nested uploads | Imports | 50 MB size cap, JSON depth limit of 64, HTML parsed with a real parser (no regex), and files that don't match the claimed tool are refused. | `test_parsers.py` |
| **Denial of service:** a zip bomb or path tricks in a writ | Verifier | Member count and size limits. Absolute, `..` and duplicate paths are refused. | `test_writ.py::test_unsafe_zip_paths_are_refused` |
| **Elevation of privilege:** the summary page runs script | Writ preview | The summary has no script, links or images, and is served with `Content-Security-Policy: default-src 'none'`. | `test_writ.py::test_summary_is_self_contained_and_has_no_score` |
| **Tampering:** Graph collection changes the tenant | Graph client | The reader has only `.Read.` permissions, and the client sends `GET` only (anything else fails in replay). Remediation (Phase 11) uses a separate app. | `test_graph_client.py::test_the_collector_only_ever_sends_get` |
| **Information disclosure:** the Graph token leaks | Graph client | The token stays in memory for one command and is never in a `repr`, error, log, database row or export. A `nextLink` to another host is refused, so the token isn't sent there. | `test_graph_client.py::test_errors_and_repr_never_contain_the_token`, `::test_next_link_to_another_host_is_refused` |
| **Information disclosure:** a client secret is committed or stored | Sign-in | There is no secret code path: certificate (key outside the repo) or device code only. | `test_graph_auth.py::test_no_secret_based_sign_in_exists` |
| **Information disclosure:** names, UPNs or object IDs from a snapshot in the UI | Identity API | Only salted tokens leave the API. Group and app names pass through `redact()`. `adj identity whois` resolves tokens locally, in the CLI only. | `test_identity.py::test_nothing_identifying_leaves_the_api` |
| **Repudiation:** "that access wasn't there" | Identity snapshots | Each raw snapshot is content-addressed and ledgered with its hash and counts. | `test_identity.py::test_storing_is_idempotent_and_ledgered` |
| **Tampering:** a reviewer sheet is edited to change what is decided on | Offline sheets | Every row carries an HMAC over item, reviewer, account, access and type, keyed per campaign from a local secret (0600, never exported). An edited or foreign row refuses the whole file, and nothing is applied. | `test_review_sheets.py::test_an_edited_row_is_refused_by_number`, `test_campaigns.py::test_a_tampered_sheet_is_refused_and_nothing_is_applied` |
| **Denial of service / XXE:** a hostile .xlsx | Sheet import | 5 MB cap; zip member, total-size and compression-ratio limits; XML parsed with `defusedxml` with DTDs forbidden; row cap. CSV cells that would start a formula are prefixed with `'` on export. | `test_review_sheets.py::test_xml_entities_are_refused`, `::test_a_zip_bomb_is_refused` |
| **Repudiation:** "I never revoked that" / "nobody reviewed it" | Access reviews | Each decision is its own ledger entry (also in bulk) with actor, channel (app or sheet) and a hash of the justification. Completion stores a hashed report and attaches it as evidence. | `test_campaigns.py::test_the_demo_review_is_complete_and_fully_ledgered` |
| **Information disclosure:** identities in a review or its report | Access API, reports | Only `user-…`/`id-…` tokens and redacted names leave the API or enter the report. Scope groups and break-glass accounts are chosen by token. | `test_campaigns.py::test_nothing_identifying_leaves_the_access_api` |
| **Tampering / elevation:** remediation removes more than was approved, or deletes an account | Remediation | Each revocation maps to exactly one request. Every request is checked against an allow-list before it is sent (only the six removal shapes; group memberships always by `/$ref`), so no user, group or app can be deleted or disabled. | `test_remediation.py::test_only_allow_listed_changes_can_be_sent`, `::test_every_action_is_one_allow_listed_request_and_none_deletes_an_object`, `test_remediation_execute.py::test_the_writer_refuses_anything_outside_the_allow_list` |
| **Denial of service:** remediation locks everyone out | Remediation | The last enabled Global Administrator (direct or through a group) is never removed; checked in the plan and again live. Break-glass accounts and the operator's own account are never touched. | `test_remediation.py::test_the_last_global_admin_is_never_removed`, `::test_break_glass_accounts_are_never_touched`, `::test_the_script_checks_live_that_a_global_admin_remains`, `test_remediation_execute.py::test_the_operator_never_changes_their_own_access` |
| **Spoofing:** a web page or another integration triggers changes in the tenant | Remediation | No HTTP endpoint writes to a tenant. Direct execution is CLI only, behind `ADJ_ENABLE_REMEDIATION=1`, with a separate app, a dry run of the same plan within 24 hours and the tenant domain typed back. MCP, webhooks and ingest have no remediation path. | `test_remediation_execute.py::test_direct_execution_is_off_unless_enabled`, `::test_a_dry_run_is_required_first`, `::test_the_tenant_domain_must_be_typed_back`, `::test_a_changed_plan_needs_a_new_dry_run` |
| **Tampering:** a partial batch leaves an unknown state | Remediation | The batch stops at the first unexpected error and reports what was done, what failed and what wasn't attempted. Each outcome is ledgered. | `test_remediation_execute.py::test_the_batch_stops_at_the_first_unexpected_error`, `test_remediation.py::test_the_script_stops_at_the_first_unexpected_error` |
| **Information disclosure:** the revocation script leaks object IDs | Script download | An explicit opt-in (a ticked acknowledgement; `includeRawIds: true` in the API), `Cache-Control: no-store`, never stored. Only its SHA-256 goes into the ledger. Remediation rows, views and ledger entries carry tokens only, and Graph error messages are redacted. | `test_remediation_store.py::test_the_script_download_is_an_explicit_ledgered_opt_in`, `::test_the_remediation_view_has_labels_and_no_raw_ids` |
| **Repudiation:** "the access was removed" / "nobody ran that" | Remediation | Plans, downloads, dry runs, executions and verifications are each ledgered. Verification comes from a later snapshot, not from the script's say-so. | `test_remediation_store.py::test_the_day_88_snapshot_verifies_one_revocation_and_not_the_other` |

## Out of scope for v1.0

- **Multi-user access control.** v1.0 is a single-operator, local-only app. Anyone who can reach `127.0.0.1` on the machine can use it.
- **A compromised host.** Someone who controls the machine has the signing key. The ledger still makes *later* tampering detectable to anyone holding an earlier writ or head hash.
