# Evidence request lists

Auditors usually send a list of evidence requests: "show that MFA is required for every user", "provide the latest access review", and so on. Adjudicator answers it from the evidence it already holds.

1. **Import the list** (.csv or .xlsx) on the **Requests** screen or with the CLI. Adjudicator finds the header row (a column headed *Request*, *Description* or *Evidence requested*; optional *ID*, *Control* and *Due date* columns), even below a few lines of preamble. Request text and the auditor's name are **redacted** with the tenant's salt before they're stored.
2. **Review the suggestions.** For each request, Adjudicator suggests the controls it names (`PR.AA-03`, `MS.AAD.1.1v1`) and attached documents whose titles match. Approve or reject each one, or link other controls and documents. Suggestions never count until a person approves them.
3. **Send back the answered list** as .xlsx or .csv. Every writ also carries the answered lists, signed with everything else.

```powershell
# PowerShell, from apps/api
.\.venv\Scripts\adj requests import .\audit-requests.xlsx --title "FY26 audit" --framework nist-csf-2
.\.venv\Scripts\adj requests show <LIST_ID>
.\.venv\Scripts\adj requests export <LIST_ID> --format xlsx --out answered.xlsx
```

```bash
# bash
.venv/bin/adj requests import audit-requests.xlsx --title "FY26 audit" --framework nist-csf-2
.venv/bin/adj requests show <LIST_ID>
.venv/bin/adj requests export <LIST_ID> --format xlsx --out answered.xlsx
```

## Provided, Partial, Missing

Computed from the approved links whenever you look, never stored:

| Status | Means |
| --- | --- |
| **Provided** | Every approved link has current evidence: a control whose status isn't No evidence and isn't stale, or an attached document. |
| **Partial** | Some approved links have current evidence and some don't. |
| **Missing** | Nothing is linked, only suggestions are waiting, or nothing linked has current evidence. |

A linked control's own status (Satisfied, Failing, Conflicting...) is shown next to it. A failing control is still evidence, and the auditor sees that it fails; Adjudicator never turns a failure into "provided and fine". Statuses are as of a moment: the API takes `?at=` to answer as of a past day, and writs answer as of the end of their period.

## What's recorded

The import (file name, its SHA-256, the number of requests and suggestions) and every decision are ledger entries. Request lists are never sent anywhere.

Use `--framework` when a list refers to controls by bare numbers (CIS `1.1.1`): without it, only references containing letters and digits are matched, to avoid false suggestions.

The sample list in `fixtures/harbourline-requests/` is fictional and written from scratch; Adjudicator doesn't copy any vendor questionnaire.
