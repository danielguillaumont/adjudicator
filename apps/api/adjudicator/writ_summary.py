"""The writ's ``summary.html``: one self-contained, accessible page. Pure.

No scripts, no external stylesheets, fonts or images, so opening it makes no
network requests (the preview endpoint also sends a CSP that forbids them).
Every value is escaped. Colours are the design system's document palette;
text meets WCAG AA.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime
from html import escape
from typing import TYPE_CHECKING, Final

from adjudicator.branding import PRODUCT_NAME
from adjudicator.status import STATUS_LABELS, STATUS_ORDER
from adjudicator.timeline import COVERAGE_ORDER, DAY_LABELS

if TYPE_CHECKING:
    from adjudicator.writ import ControlView, StatusView, WritContent

TOOL_LABELS: Final = {
    "maester": "Maester",
    "scubagear": "ScubaGear",
    "prowler": "Prowler",
    "tcm": "Microsoft TCM",
}
OUTCOME_LABELS: Final = {
    "pass": "Pass",  # nosec B105 - an outcome label, not a password
    "fail": "Fail",
    "warn": "Warning",
    "manual": "Manual",
    "not_applicable": "Not applicable",
    "skipped": "Skipped",
    "error": "Error",
}
DECISION_LABELS: Final = {
    "effective": "Effective",
    "ineffective": "Ineffective",
    "not_applicable": "Not applicable",
}

_CSS: Final = """
:root{--bg:#f1ece1;--surface:#f7f3ea;--text:#26231e;--muted:#5b554b;--border:#d7cfc0;
--accent:#6e5a2e;--fail-t:#8a2b2b;--fail-b:#f5e1df;--part-t:#6e4c0e;--part-b:#f4e9d3;
--ok-t:#2c6340;--ok-b:#e1eee3;--none-t:#4a4f54;--none-b:#e9e6df;--exc-t:#2a5574;--exc-b:#e0eaf2}
*{box-sizing:border-box}
html{background:var(--bg)}
body{margin:0;color:var(--text);background:var(--bg);
font:15px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
main{max-width:1080px;margin:0 auto;padding:40px 20px 64px}
h1{font:600 28px/1.2 Georgia,"Times New Roman",serif;margin:6px 0 8px}
h2{font:600 19px/1.3 Georgia,"Times New Roman",serif;margin:40px 0 10px;padding-top:16px;
border-top:1px solid var(--border)}
h3{font-size:15px;margin:20px 0 6px}
p{margin:6px 0}
.eyebrow{color:var(--accent);font-size:12px;font-weight:600;letter-spacing:.12em;
text-transform:uppercase}
.meta{color:var(--muted)}
.box{background:var(--surface);border:1px solid var(--border);border-radius:10px;
padding:14px 18px;margin:14px 0}
.warn{border-color:#c99b4a;background:#f6ead2}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 18px;margin:0}
dt{color:var(--muted)}dd{margin:0;overflow-wrap:anywhere}
code,.mono{font-family:ui-monospace,"Cascadia Mono",Consolas,"Courier New",monospace;
font-size:13px}
.scroll{overflow-x:auto;border:1px solid var(--border);border-radius:10px;
background:var(--surface)}
table{border-collapse:collapse;width:100%;min-width:640px;font-size:14px}
caption{text-align:left;padding:10px 14px;color:var(--muted);font-size:13px}
th,td{text-align:left;vertical-align:top;padding:8px 14px;border-top:1px solid var(--border)}
thead th{font-size:12px;color:var(--muted);font-weight:600;border-top:0}
.chip{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;font-weight:600;
white-space:nowrap;border:1px solid currentColor}
.s-failing{color:var(--fail-t);background:var(--fail-b)}.s-partial{color:var(--part-t);
background:var(--part-b)}
.s-conflicting{color:var(--fail-t);background:var(--surface);border-style:dashed}
.s-satisfied{color:var(--ok-t);background:var(--ok-b)}.s-no_evidence{color:var(--none-t);
background:var(--none-b)}
.s-excepted{color:var(--exc-t);background:var(--exc-b)}.s-stale{color:var(--part-t);
background:var(--surface)}
.counts{display:flex;flex-wrap:wrap;gap:8px 18px;list-style:none;padding:0;margin:8px 0}
.reasons{color:var(--muted);font-size:13px;margin:2px 0 0}
.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.worse{color:var(--fail-t)}.better{color:var(--ok-t)}
ul.plain{padding-left:18px}
@media print{body{background:#fff}main{padding:0}.scroll{overflow:visible}h2{break-after:avoid}
tr{break-inside:avoid}}
"""


def _day(value: date | datetime) -> str:
    if isinstance(value, datetime):
        value = value.astimezone(UTC).date()
    return value.strftime("%d %b %Y").lstrip("0")


def _when(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _chip(status: str, label: str | None = None) -> str:
    return f'<span class="chip s-{escape(status)}">{escape(label or STATUS_LABELS[status])}</span>'


def _status(view: StatusView) -> str:
    out = _chip(view.status)
    if view.stale:
        out += " " + _chip("stale", "Stale")
    return out


def _table(label: str, head: list[str], rows: list[str]) -> str:
    headers = "".join(f'<th scope="col">{escape(h)}</th>' for h in head)
    return (
        f'<div class="scroll" role="region" aria-label="{escape(label)}" tabindex="0">'
        f"<table><caption>{escape(label)}</caption><thead><tr>{headers}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _control_row(c: ControlView) -> str:
    reasons = " ".join(c.end.reasons)
    evidence = []
    if c.checks:
        evidence.append(f"{len(c.checks)} mapped check{'s' if len(c.checks) != 1 else ''}")
    if c.result_count:
        evidence.append(f"{c.result_count} results in the period")
    if c.documents:
        evidence.append(f"{len(c.documents)} document{'s' if len(c.documents) != 1 else ''}")
    ruling = ""
    if c.ruling:
        state = "current" if c.ruling["state"] == "current" else "stale"
        ruling = (
            f"{escape(DECISION_LABELS.get(c.ruling['decision'], c.ruling['decision']))} ({state})"
        )
    return (
        f'<tr><th scope="row" class="mono">{escape(c.ref)}</th>'
        f"<td>{escape(c.title)}"
        + (f'<p class="reasons">{escape(reasons)}</p>' if reasons else "")
        + f"</td><td>{_status(c.start)}</td><td>{_status(c.end)}</td>"
        f"<td>{escape(', '.join(evidence) or 'None')}</td><td>{ruling or '—'}</td></tr>"
    )


def _coverage_row(c: ControlView) -> str:
    assert c.coverage is not None  # nosec B101 - only called for measured controls
    cells = "".join(f'<td class="num">{c.coverage.of(s)}</td>' for s in COVERAGE_ORDER)
    return (
        f'<tr><th scope="row" class="mono">{escape(c.ref)}</th>'
        f"<td>{escape(c.title)}"
        f'<p class="reasons">{escape(c.coverage.line)}</p></td>{cells}</tr>'
    )


def render_summary(content: WritContent, *, preview: bool = False) -> str:
    t, f, p = content.tenant, content.framework, content.period
    end_counts = Counter(c.end.status for c in content.controls)
    stale = sum(1 for c in content.controls if c.end.stale)
    parts: list[str] = []
    add = parts.append

    title = f"Writ (evidence pack): {f.name}, {t.display_name}"
    add(f'<p class="eyebrow">{escape(PRODUCT_NAME)} · Writ (evidence pack)</p>')
    add(f"<h1>{escape(f.name)}</h1>")
    add(
        f'<p class="meta">{escape(t.display_name)} · {escape(t.primary_domain)} · '
        f"{_day(p.start)} to {_day(p.end)} (UTC)</p>"
    )
    if preview:
        add(
            '<div class="box"><strong>Preview.</strong> This page is not signed. '
            "Download the writ for the signed, verifiable pack.</div>"
        )
    if content.include_raw:
        add(
            '<div class="box warn" role="note"><strong>Contains unredacted data.</strong> '
            "This writ includes raw tool output in <code>raw/</code>, with user names, "
            "object IDs and IP addresses. Share it only with people allowed to see them.</div>"
        )
    add('<div class="box"><dl>')
    rows = [
        ("Generated", f"{_when(content.generated_at)} by {escape(content.generated_by)}"),
        ("Statuses as of", _when(content.status_at)),
        ("Framework version", escape(f.version)),
        (
            "Checkpoint",
            (
                f"entry {content.checkpoint_entry['seq']}: entries 1 to {content.tree_size}, "
                f"Merkle root <code>{escape(content.root_hash)}</code>"
            )
            if content.checkpoint_entry
            else f"made at export (entries 1 to {content.tree_size})",
        ),
        (
            "Timestamp",
            (
                f"{escape(str(content.timestamp_entry['payload'].get('genTime')))} from "
                f"{escape(str(content.timestamp_entry['payload'].get('tsa')))} (RFC 3161)"
            )
            if content.timestamp_entry
            else "none (timestamps are off or the TSA didn't answer)",
        ),
        ("Signing key ID", f"<code>{escape(content.key_id)}</code>"),
        (
            "Redaction",
            "User names, emails, object IDs and IPs in check details, notes and "
            "justifications are replaced with stable tokens.",
        ),
    ]
    for term, value in rows:
        add(f"<dt>{escape(term)}</dt><dd>{value}</dd>")
    add("</dl></div>")

    add('<h2 id="status">Status at the end of the period</h2>')
    add(
        f"<p>{len(content.controls)} controls, counted by status. There is no overall score; "
        "each status has its reasons below.</p>"
    )
    add('<ul class="counts">')
    for status in STATUS_ORDER:
        if end_counts.get(status):
            add(f"<li>{_chip(status)} {end_counts[status]}</li>")
    if stale:
        add(f"<li>{_chip('stale', 'Stale')} {stale}</li>")
    add("</ul>")

    add('<h2 id="collection">Collection</h2>')
    add('<p>Days without a run are unknown, never assumed passing.</p><ul class="plain">')
    for cov in content.coverage:
        label = TOOL_LABELS.get(cov.tool, cov.tool)
        if cov.runs == 0:
            add(f"<li><strong>{label}</strong>: no runs in the period.</li>")
            continue
        rhythm = ""
        if cov.usual_days:
            every = "every day" if cov.usual_days == 1 else f"every {cov.usual_days} days"
            rhythm = f" It usually ran {every}"
            if cov.long_gaps:
                spans = [
                    _day(a) if a == b else f"{_day(a)} to {_day(b)}" for a, b in cov.long_gaps[:12]
                ]
                more = len(cov.long_gaps) - 12
                rhythm += (
                    f"; longer gaps: {escape('; '.join(spans))}"
                    + (f" and {more} more" if more > 0 else "")
                    + "."
                )
            else:
                rhythm += ", with no longer gaps."
        add(
            f"<li><strong>{label}</strong>: {cov.runs} runs; ran on {cov.collected} of "
            f"{cov.days} days, {cov.days - cov.collected} unknown.{rhythm}</li>"
        )
    add("</ul>")

    measured = [c for c in content.controls if c.coverage is not None]
    add('<h2 id="coverage">Coverage over the period</h2>')
    add(
        "<p>Days per status for each control with mapped checks, measured from runs. A day "
        "counts only if a tool with checks mapped to the control ran that day (UTC); every "
        "other day is unknown, never assumed satisfied. A satisfied day on evidence older than "
        "the control's freshness window counts as stale. The daily statuses are in "
        "<code>controls.json</code>.</p>"
    )
    if measured:
        add(
            _table(
                f"Days per status, {p.days} days",
                ["Ref", "Control", *[DAY_LABELS[s] for s in COVERAGE_ORDER]],
                [_coverage_row(c) for c in measured],
            )
        )
    else:
        add("<p>No control in this framework has approved check mappings yet.</p>")

    shown = [c for c in content.controls if _has_activity(c)]
    hidden = len(content.controls) - len(shown)
    add('<h2 id="controls">Controls</h2>')
    add(
        "<p>Status at the start and end of the period, with the reasons for the end status. "
        "Mapped-check results and attached documents are in <code>controls/</code>; every "
        "control is in <code>controls.json</code>.</p>"
    )
    if hidden:
        add(
            f"<p>{hidden} control{'s' if hidden != 1 else ''} had no evidence, ruling or "
            "exception in the period; they are listed under Gaps.</p>"
        )
    if shown:
        add(
            _table(
                "Controls with evidence, a ruling or an exception in the period",
                ["Ref", "Control", "Start", "End", "Evidence", "Ruling (attestation)"],
                [_control_row(c) for c in shown],
            )
        )

    add('<h2 id="changes">Check changes in the period</h2>')
    if content.drift:
        add(
            _table(
                "Mapped checks whose result changed between consecutive runs",
                ["Day", "Check", "Change", "Controls"],
                [
                    f'<tr><td class="mono">{_day(d.executed_at)}</td>'
                    f'<td><span class="mono">{escape(d.check_ref)}</span><br>{escape(d.title)}</td>'
                    f'<td class="{"worse" if d.regression else "better"}">'
                    f"{escape(OUTCOME_LABELS.get(d.before, d.before))} → "
                    f"{escape(OUTCOME_LABELS.get(d.after, d.after))}"
                    f"{' (worse)' if d.regression else ' (better)'}</td>"
                    f'<td class="mono">{escape(", ".join(d.controls))}</td></tr>'
                    for d in content.drift
                ],
            )
        )
    else:
        add("<p>No mapped check changed its result between runs in the period.</p>")

    add('<h2 id="rulings">Rulings (attestations)</h2>')
    if content.rulings:
        add(
            _table(
                "Rulings recorded in the period, and those in force at its end",
                ["Control", "Decision", "Recorded", "State at end", "Note"],
                [
                    f'<tr><th scope="row" class="mono">{escape(r["controlRef"])}</th>'
                    f"<td>{escape(DECISION_LABELS.get(r['decision'], r['decision']))}</td>"
                    f"<td>{escape(r['createdAt'][:10])} by {escape(r['author'])}</td>"
                    f"<td>{escape(_ruling_state(r))}</td><td>{escape(r['note'])}</td></tr>"
                    for r in content.rulings
                ],
            )
        )
    else:
        add("<p>No ruling was recorded in the period or in force at its end.</p>")

    add('<h2 id="exceptions">Exceptions</h2>')
    if content.exceptions:
        add(
            _table(
                "Exceptions that applied at any time in the period",
                ["Control", "From", "Expires", "State at end", "Owner", "Justification"],
                [
                    f'<tr><th scope="row" class="mono">{escape(e["controlRef"])}</th>'
                    f"<td>{escape(e['startsAt'][:10])}</td><td>{escape(e['expiresAt'][:10])}</td>"
                    f"<td>{escape(e['stateAtEnd'].capitalize())}</td><td>{escape(e['ownerName'])}</td>"
                    f"<td>{escape(e['justification'])}</td></tr>"
                    for e in content.exceptions
                ],
            )
        )
    else:
        add("<p>No exception applied in the period.</p>")

    add('<h2 id="gaps">Gaps</h2><ul class="plain">')
    no_evidence = [c.ref for c in content.controls if c.end.status == "no_evidence"]
    stale_refs = [c.ref for c in content.controls if c.end.stale]
    add(
        f"<li>{len(no_evidence)} control{'s' if len(no_evidence) != 1 else ''} had no evidence at "
        "the end of the period"
        + (
            f': <span class="mono">{escape(", ".join(no_evidence[:200]))}</span>'
            if no_evidence
            else ""
        )
        + (f" and {len(no_evidence) - 200} more" if len(no_evidence) > 200 else "")
        + ".</li>"
    )
    add(
        f"<li>{len(stale_refs)} control{'s' if len(stale_refs) != 1 else ''} had stale evidence"
        + (f': <span class="mono">{escape(", ".join(stale_refs))}</span>' if stale_refs else "")
        + ".</li>"
    )
    unknown = sum(c.days - c.collected for c in content.coverage if c.runs)
    add(f"<li>{unknown} tool-days without a run (see Collection).</li></ul>")

    if content.workloads is not None:
        levels: dict[str, int] = {}
        for item in content.workloads["workloads"]:
            levels[item["level"]] = levels.get(item["level"], 0) + 1
        taken = escape(content.workloads["snapshotTakenAt"][:10])
        add('<h2 id="workloads">Workload identities</h2>')
        add(
            f"<p>From the identity snapshot of {taken}: "
            f"{levels.get('critical', 0)} critical, {levels.get('high', 0)} high, "
            f"{levels.get('medium', 0)} medium. Critical means a permission as good as Global "
            "Administrator. Details in <code>identity/workloads.json</code>.</p>"
        )

    if content.review_quality:
        add('<h2 id="review-quality">Access reviews</h2><ul>')
        for review in content.review_quality:
            notes = []
            if review["rubberStamps"]:
                n = review["rubberStamps"]
                notes.append(
                    f"{n} reviewer{'s' if n != 1 else ''} flagged as a possible rubber stamp"
                )
            if review["streaks"]:
                notes.append(
                    f"{review['streaks']} items kept by the same reviewer 3+ reviews running"
                )
            if not review["qualityRecorded"]:
                notes.append("completed before review-quality evidence was recorded")
            detail = "; ".join(notes) if notes else "no review-quality flags"
            add(
                f"<li>{escape(review['name'])}, completed {escape(review['completedAt'][:10])}: "
                f"{review['items']} items, {escape(detail)}.</li>"
            )
        add(
            "</ul><p>Each review's report, with how decisions were made, "
            "is in its controls' evidence.</p>"
        )

    if content.conditional_access is not None:
        ca = content.conditional_access
        on = sum(1 for p in ca["policies"] if p["state"] == "enabled")
        add('<h2 id="conditional-access">Conditional Access</h2>')
        add(
            f"<p>{len(ca['policies'])} policies at the end of the period ({on} on), from the "
            f"snapshot of {escape(ca['snapshotTakenAt'][:10])}. "
            f"{len(ca['changes'])} change{'s' if len(ca['changes']) != 1 else ''} seen during it"
            + (":</p><ul>" if ca["changes"] else ".</p>")
        )
        for change in ca["changes"]:
            add(
                f"<li>{escape(change['seenAt'][:10])}: {escape(change['name'])}: "
                f"{escape('; '.join(change['lines']))}</li>"
            )
        if ca["changes"]:
            add("</ul>")
        add(
            "<p>Each policy in plain English: "
            "<code>configuration/conditional-access.json</code>.</p>"
        )

    if content.posture is not None:
        posture = content.posture
        add('<h2 id="posture">Authentication methods and Secure Score</h2>')
        methods = posture.get("authenticationMethods")
        if methods:
            add("<ul>" + "".join(f"<li>{escape(m)}</li>" for m in methods["methods"]) + "</ul>")
            for change in methods["changes"]:
                add(
                    f"<p>Changed {escape(change['seenAt'][:10])}: "
                    f"{escape('; '.join(change['lines']))}.</p>"
                )
        score = posture["secureScore"]
        if score["days"]:
            first, last = score["days"][0], score["days"][-1]
            add(
                f"<p>Microsoft Secure Score (Microsoft's number, not an Adjudicator status): "
                f"{escape(first['current'])} of {escape(first['max'])} points on "
                f"{escape(first['day'])}, {escape(last['current'])} of {escape(last['max'])} on "
                f"{escape(last['day'])}; {len(score['days'])} days kept.</p>"
            )
        add("<p>Details: <code>configuration/authentication-and-secure-score.json</code>.</p>")

    if content.policy_documents is not None:
        add('<h2 id="policy-documents">Policy documents</h2>')
        items = []
        for doc in content.policy_documents["documents"]:
            reviewed = "; ".join(
                f"{r['reviewedAt'][:10]} by {r['reviewer']} (version {r['version']})"
                for r in doc["reviewsInPeriod"]
            )
            items.append(
                f"<li><strong>{escape(doc['title'])}</strong>, version "
                f"{escape(doc['version'] or '')}, owner {escape(doc['owner'])}, reviewed "
                f"{escape(doc['cadence'])}: {escape(doc['stateLabel'] or '')}. "
                f"{escape(doc['reason'] or '')}"
                + (f" Reviewed in the period: {escape(reviewed)}." if reviewed else "")
                + "</li>"
            )
        add("<ul>" + "".join(items) + "</ul>")
        add("<p>Details: <code>documents/policy-documents.json</code>.</p>")

    if content.policy is not None:
        policy = content.policy
        add('<h2 id="policy">Policy repository (change control)</h2>')
        syncs = policy["syncs"]
        if syncs:
            add(
                f"<p>{len(syncs)} sync{'s' if len(syncs) != 1 else ''} from the reviewed policy "
                "repository in the period, each ledgered with the commit it applied:</p>"
            )
            items = []
            for sync in syncs:
                commits = "".join(
                    f"<li><code>{escape(c['sha'][:12])}</code> {escape(c['author'])}, "
                    f"{escape(c['committedAt'][:10])}: {escape(c['subject'])}</li>"
                    for c in sync["commits"]
                )
                changes = "; ".join(sync["changes"]) or "no changes"
                items.append(
                    f"<li>{escape(sync['syncedAt'][:10])}: commit "
                    f"<code>{escape(sync['commit'][:12])}</code> by {escape(sync['author'])}. "
                    f"{escape(changes)}<ul>{commits}</ul></li>"
                )
            add("<ul>" + "".join(items) + "</ul>")
        else:
            add("<p>No syncs from the policy repository in the period.</p>")
        drift = policy["driftAtExport"]
        if drift:
            add(
                "<p>Changed in Adjudicator but not in the repository at export: "
                + escape("; ".join(drift))
                + "</p>"
            )
        else:
            add("<p>No drift from the repository at export.</p>")
        add("<p>Details: <code>configuration/policy-repository.json</code>.</p>")

    if content.tier0 is not None:
        paths = content.tier0["paths"]
        direct = sum(1 for path in paths if path["direct"])
        add('<h2 id="tier0">Paths to tier 0</h2>')
        add(
            f"<p>{direct} principal{'s' if direct != 1 else ''} held a tier-0 role or "
            f"permission directly and {len(paths) - direct} more could obtain one through "
            "groups, ownership or app control. Routes in <code>identity/tier0.json</code>.</p>"
        )

    if content.sod is not None:
        sod_matches = content.sod["matches"]
        add('<h2 id="sod">Separation of duties</h2>')
        if sod_matches:
            add("<ul>")
            for match in sod_matches:
                add(f"<li>{escape(match['sentence'])}</li>")
            add("</ul>")
        else:
            add(
                f"<p>Nobody matched the {len(content.sod['rules'])} separation-of-duties rules.</p>"
            )
        add("<p>Rules, sources and matches in <code>identity/sod.json</code>.</p>")

    if content.request_lists:
        add('<h2 id="requests">Evidence requests</h2>')
        add(
            "<p>Auditors' request lists and how each request is answered, as of the end of "
            "the period. The answered lists are in <code>requests/</code>.</p><ul>"
        )
        for view in content.request_lists:
            counts = view.counts
            add(
                f"<li>{escape(view.title)}: {counts['provided']} provided, "
                f"{counts['partial']} partial, {counts['missing']} missing "
                f"(of {len(view.requests)}).</li>"
            )
        add("</ul>")

    add('<h2 id="verify">Verify this writ</h2>')
    add(
        "<p>Every file in the zip is listed with its SHA-256 in <code>manifest.json</code>, "
        "which is signed with the ledger's Ed25519 key. <code>ledger/entries.jsonl</code> holds "
        f"the {len(content.entries)} ledger entries for this tenant (and tenant-less ones), each "
        f"with a Merkle proof that it's in the signed checkpoint of entries 1 to "
        f"{content.tree_size}. The {content.omitted_count} entries for other tenants are left "
        "out entirely. To check it offline, open <code>verify.html</code> from the zip in a "
        "browser and choose the zip, or run:</p>"
    )
    add(f"<p><code>python verify.py writ.zip --key-id {escape(content.key_id)}</code></p>")
    add(
        '<p class="meta">Get the key ID from the tenant owner (<code>adj ledger key</code>), '
        "not from this page. Any change to any file makes verification fail and names the file.</p>"
    )

    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>{_CSS}</style></head>"
        f"<body><main>{''.join(parts)}</main></body></html>\n"
    )


def _has_activity(c: ControlView) -> bool:
    quiet = c.start.status == c.end.status == "no_evidence" and not c.end.stale
    return not quiet or bool(c.result_count or c.documents or c.ruling or c.exception_ids)


def _ruling_state(row: dict[str, object]) -> str:
    if not row.get("inForceAtEnd"):
        return "Superseded"
    if row.get("stateAtEnd") == "current":
        return "Current"
    reasons = row.get("staleReasons")
    if isinstance(reasons, list) and reasons:
        return "Stale: " + " ".join(str(r) for r in reasons)
    return "Stale"
