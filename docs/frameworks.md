# Frameworks and mappings

A **mapping** says "a passing result of this check is evidence for this control". Statuses (Phase 5) use only **approved** mappings.

## What ships

| Framework | Key | Controls | Text | Licence |
| --- | --- | --- | --- | --- |
| NIST Cybersecurity Framework 2.0 | `nist-csf-2` | 106 subcategories | Full | Public domain (NIST CSWP 29) |
| CISA SCuBA Microsoft 365 baselines (ScubaGear 2.0.0) | `cisa-scuba` | 109 policies | Full | CC0 1.0 |
| CIS Microsoft 365 Foundations Benchmark v7.0.0 | `cis-m365` | 144 recommendations Maester tests | IDs + short neutral titles | © CIS: text not included |
| ISO/IEC 27001:2022 Annex A | `iso-27001-2022` | 93 controls | IDs + short neutral titles | © ISO/IEC: text not included |
| SOC 2 Trust Services Criteria (2017, 2022 points of focus) | `soc2-tsc-2017` | 61 criteria | IDs + short neutral titles | © AICPA: text not included |

The titles for CIS, ISO and SOC 2 were written for Adjudicator. They are at most 60 characters and copy no wording from the standards. A test fails if any IDs-only catalog contains text longer than a control's title.

## Mapping origins

| Origin | Where it comes from | Starts as |
| --- | --- | --- |
| Curated | `catalogs/mappings/*.yaml`, each with a one-line rationale | Approved |
| Automatic (also *curated*) | ScubaGear policy → its own SCuBA control; Maester `CIS.M365.x` test → its own CIS control | Approved |
| AI suggestion | The configured model, grounded in the control text | **Pending** |
| Added by you | `POST /api/mappings` | Approved |

Every check in the fixtures (25 Maester tests and 109 ScubaGear policies) has a curated NIST CSF 2.0 mapping. Coverage of every Maester test isn't a goal.

You can reject any mapping, including curated ones. A later catalog sync never changes your decision. Every approval or rejection is recorded in the ledger as `mapping.decided`, with the check, control, origin and a hash of the rationale and any note.

## Commands

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj catalog validate                    # schema + licensing checks, no database
.\.venv\Scripts\adj catalog sync                        # also run by `adj db upgrade`
.\.venv\Scripts\adj catalog list
.\.venv\Scripts\adj catalog import-text iso-27001-2022 C:\path\to\my-iso-text.csv
```

```bash
# bash, from apps/api
.venv/bin/adj catalog validate
.venv/bin/adj catalog sync
.venv/bin/adj catalog list
.venv/bin/adj catalog import-text iso-27001-2022 ~/my-iso-text.csv
```

A sync that changes anything appends a `catalog.synced` ledger entry holding the hash of every catalog and mapping file. That makes it possible to prove which mapping set was in force at any time. A sync never deletes controls or mappings.

### Your own licensed text

If you hold a licence for CIS, ISO 27001 or SOC 2, `adj catalog import-text` attaches your copy to the IDs. Use a CSV with a `ref,text` header, or a JSON object of `{"ref": "text"}` pairs. The text:

- stays in your local database and is shown only in your UI;
- is never committed, never sent to an AI provider, and never exported unless you opt in (Phase 7).

The command prints only counts, never the text.

## AI suggestions

AI suggestions are off by default. To turn them on, set `ADJ_AI_PROVIDER` (`anthropic` or `openai`), `ADJ_AI_MODEL` and `ADJ_AI_API_KEY`. `ADJ_AI_PROVIDER=fake` uses an offline keyword matcher, so you can try the flow without a network. It is not a model, and its rationales say so.

On **Frameworks → Ask for mapping suggestions**, pick one check and one framework with full text, then tick the consent box. Each request needs its own consent.

- **Sent:** the check's reference and title, and the published text of every control in that framework.
- **Never sent:** tenant names, domains, IDs, results, details, or licensed text.
- **Validated:** the model may propose up to 5 controls. Each needs a one-line rationale and an excerpt copied **word for word** from that control's text. If any item names an unknown control, quotes text that isn't in the control, or is malformed, the whole answer is rejected and nothing is saved.
- **Stored:** accepted suggestions land as **pending**. They don't count until you approve them, and the approval is ledgered.
- **Errors:** refusals, timeouts, rate limits and bad keys come back as one plain sentence. Provider response bodies are never shown or stored.

## File format

```yaml
schema: adjudicator.catalog/v1
key: nist-csf-2                  # lowercase, digits, dashes
name: NIST Cybersecurity Framework
version: "2.0"
licence: "Public domain (…)"     # required
source: "https://…"              # required, https
text_included: true              # false → controls may carry only ref, family and title (≤ 60 chars)
auto_map_prefix: "scuba:"        # optional: check ref = prefix + control ref
controls:
  - ref: "PR.AA-03"
    family: "Protect (PR) / Identity Management, Authentication, and Access Control (PR.AA)"
    title: "Users, services, and hardware are authenticated"
    text: "Users, services, and hardware are authenticated"
```

```yaml
schema: adjudicator.mappings/v1
framework: nist-csf-2
origin: curated
mappings:
  - check: "maester:MT.1007"
    control: "PR.AA-03"
    rationale: "Every user must use MFA to sign in."
```

The catalogs are generated by the scripts in `scripts/catalogs/`, and a test checks that the files match their generators. The NIST extractor needs the CSWP 29 PDF; its docstring has the command.
