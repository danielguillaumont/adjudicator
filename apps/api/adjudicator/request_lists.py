"""Auditor evidence request lists (v3 M6, ADR 0028).

An auditor sends a list of evidence requests (CSV or XLSX). The owner imports it;
Adjudicator suggests, for each request, the controls it names and documents whose
titles match. A person approves or rejects each suggestion, or links other controls and
documents. Each request is then **Provided**, **Partial** or **Missing**, computed from
the approved links at the time asked, never stored:

- Missing: no approved link has evidence.
- Provided: every approved link has current evidence (a control whose status isn't
  No evidence or stale, or an attached document).
- Partial: anything in between.

A control's own status (Satisfied, Failing, ...) is shown next to it: a failing result is
evidence, and the auditor sees that it fails. Import and every decision are ledgered.
Request text and the auditor's name are redacted with the tenant's salt before storage.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.dockets import build_dockets
from adjudicator.models import (
    Control,
    EvidenceItem,
    EvidenceRequest,
    Framework,
    RequestLink,
    RequestList,
    Tenant,
    utcnow,
)
from adjudicator.provenance import sha256_bytes
from adjudicator.redaction import redact
from adjudicator.review_sheets import SheetRefused, read_table, write_table_csv, write_table_xlsx
from adjudicator.status import STATUS_LABELS

RequestStatus = Literal["provided", "partial", "missing"]
REQUEST_LABELS: Final[dict[str, str]] = {
    "provided": "Provided",
    "partial": "Partial",
    "missing": "Missing",
}
MAX_REQUESTS: Final = 2_000
MAX_TEXT: Final = 4_000

# Header names auditors use, lower-cased, for each column we read.
_HEADERS: Final[dict[str, tuple[str, ...]]] = {
    "ref": ("request id", "id", "ref", "reference", "request #", "#", "no.", "number", "item"),
    "text": (
        "request",
        "evidence requested",
        "evidence request",
        "description",
        "requested evidence",
        "request description",
        "details",
    ),
    "hint": ("control", "controls", "control id", "control ref", "criteria", "requirement"),
    "due": ("due", "due date", "date due", "deadline"),
}
_WORD: Final = re.compile(r"[A-Za-z][A-Za-z0-9-]{3,}")
_STOP_WORDS: Final = (
    "please provide evidence copy list show that this with from have each your which "
    "their there these those were been being when where what over under into upon also only"
)
_STOP: Final = frozenset(_STOP_WORDS.split(" "))


class RequestProblem(ValueError):
    """The file or the decision can't be used. The message says why."""


# ------------------------------------------------------------------ reading


@dataclass(frozen=True)
class ParsedRequest:
    position: int
    ref: str
    text: str
    hint: str | None
    due: date | None


def _columns(header: Sequence[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    for index, cell in enumerate(header):
        name = " ".join(cell.strip().lower().split())
        for key, names in _HEADERS.items():
            if name in names and key not in found:
                found[key] = index
    if "text" not in found:
        raise RequestProblem(
            "The list needs a column for the request itself, headed Request, Description or "
            "Evidence requested."
        )
    return found


def _due(value: str, row: int) -> date | None:
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        pass
    if re.fullmatch(r"\d+(\.0+)?", value):  # an Excel serial date
        serial = int(float(value))
        if 30_000 < serial < 80_000:
            return date.fromordinal(date(1899, 12, 30).toordinal() + serial)
    raise RequestProblem(f"Row {row}: the due date {value!r} isn't a date (use YYYY-MM-DD).")


def parse_list(data: bytes, filename: str) -> list[ParsedRequest]:
    """Requests from an auditor's CSV or XLSX. The header row is the first row that names
    a request column."""
    try:
        table = read_table(data, filename, what="request list")
    except SheetRefused as error:
        raise RequestProblem(str(error)) from None
    start = next(
        (
            i
            for i, row in enumerate(table[:20])
            if any(" ".join(c.strip().lower().split()) in _HEADERS["text"] for c in row)
        ),
        None,
    )
    if start is None:
        raise RequestProblem(
            "No header row found. The first rows should include a column headed Request, "
            "Description or Evidence requested."
        )
    columns = _columns(table[start])
    requests: list[ParsedRequest] = []
    for number, line in enumerate(table[start + 1 :], start=start + 2):

        def cell(key: str, line: list[str] = line) -> str:
            index = columns.get(key)
            return line[index].strip() if index is not None and index < len(line) else ""

        text = cell("text")
        if not text:
            continue
        if len(requests) >= MAX_REQUESTS:
            raise RequestProblem(f"The list has more than {MAX_REQUESTS} requests.")
        position = len(requests) + 1
        requests.append(
            ParsedRequest(
                position=position,
                ref=(cell("ref") or str(position))[:80],
                text=text[:MAX_TEXT],
                hint=cell("hint")[:MAX_TEXT] or None,
                due=_due(cell("due"), number),
            )
        )
    if not requests:
        raise RequestProblem("The list has a header but no requests.")
    refs = [r.ref for r in requests]
    duplicates = sorted({r for r in refs if refs.count(r) > 1})
    if duplicates:
        raise RequestProblem(f"Request IDs must be unique: {', '.join(duplicates[:5])}.")
    return requests


# ------------------------------------------------------------------ suggestions


def _ref_pattern(ref: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w.])" + re.escape(ref) + r"(?![\w(])", re.IGNORECASE)


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text)} - _STOP


def suggest_controls(text: str, controls: Iterable[Control]) -> list[Control]:
    """Controls whose reference appears in the text. Purely numeric references (CIS
    "1.1.1") only match when the list names their framework."""
    found = []
    for control in controls:
        if _ref_pattern(control.ref).search(text):
            found.append(control)
    return found


def suggest_documents(text: str, documents: Iterable[EvidenceItem]) -> list[EvidenceItem]:
    """Documents whose title shares at least two significant words with the request."""
    words = _words(text)
    return [d for d in documents if len(words & _words(d.title)) >= 2]


# ------------------------------------------------------------------ storing


def _candidates(session: Session, framework_key: str | None) -> list[Control]:
    query = select(Control).join(Framework)
    if framework_key:
        query = query.where(Framework.key == framework_key)
    controls = list(session.scalars(query))
    if framework_key:
        return controls
    # Without a framework, a reference must look like one: letters and digits.
    return [c for c in controls if re.search(r"[A-Za-z]", c.ref) and re.search(r"\d", c.ref)]


def _documents(session: Session, tenant: Tenant) -> list[EvidenceItem]:
    return list(
        session.scalars(
            select(EvidenceItem).where(
                EvidenceItem.tenant_id == tenant.id, EvidenceItem.artifact_sha256.is_not(None)
            )
        )
    )


def import_list(
    session: Session,
    *,
    tenant: Tenant,
    title: str,
    data: bytes,
    filename: str,
    actor: str,
    data_dir: Path,
    auditor: str | None = None,
    framework_key: str | None = None,
) -> RequestList:
    """Store a request list with suggested links. Commits and ledgers it."""
    title = " ".join(title.split())[:200]
    if not title:
        raise RequestProblem("Give the list a title, such as the audit's name.")
    if (
        framework_key
        and session.scalar(select(Framework).where(Framework.key == framework_key)) is None
    ):
        raise RequestProblem(f"No framework {framework_key!r}.")
    parsed = parse_list(data, filename)
    salt = tenant.redaction_salt
    request_list = RequestList(
        tenant_id=tenant.id,
        title=title,
        auditor_redacted=redact(auditor.strip(), salt)[:200]
        if auditor and auditor.strip()
        else None,
        framework_key=framework_key,
        source_file=Path(filename).name[:300],
        source_sha256=sha256_bytes(data),
        created_by=actor,
    )
    session.add(request_list)
    session.flush()
    controls = _candidates(session, framework_key)
    documents = _documents(session, tenant)
    suggested = 0
    for item in parsed:
        request = EvidenceRequest(
            list_id=request_list.id,
            position=item.position,
            ref=item.ref,
            text_redacted=redact(item.text, salt),
            hint_redacted=redact(item.hint, salt) if item.hint else None,
            due_on=item.due,
        )
        session.add(request)
        session.flush()
        haystack = f"{item.text}\n{item.hint or ''}"
        for control in suggest_controls(haystack, controls):
            session.add(
                RequestLink(
                    request_id=request.id,
                    control_id=control.id,
                    origin="suggested",
                    status="pending",
                    reason=f"The request names {control.ref}.",
                )
            )
            suggested += 1
        for document in suggest_documents(item.text, documents):
            session.add(
                RequestLink(
                    request_id=request.id,
                    evidence_id=document.id,
                    origin="suggested",
                    status="pending",
                    reason="The document's title matches words in the request.",
                )
            )
            suggested += 1
    session.flush()
    ledger.append(
        session,
        entry_type="requests.imported",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "listId": str(request_list.id),
            "title": title,
            "file": request_list.source_file,
            "sha256": request_list.source_sha256,
            "framework": framework_key,
            "requests": len(parsed),
            "suggestions": suggested,
        },
    )
    session.commit()
    return request_list


def _link_payload(link: RequestLink) -> dict[str, Any]:
    target: dict[str, Any]
    if link.control is not None:
        target = {
            "kind": "control",
            "framework": link.control.framework.key,
            "control": link.control.ref,
        }
    else:
        evidence = link.evidence
        target = {
            "kind": "document",
            "evidenceId": str(link.evidence_id),
            "artifactSha256": evidence.artifact_sha256 if evidence else None,
        }
    request = link.request
    return {
        "listId": str(request.list_id),
        "request": request.ref,
        "linkId": str(link.id),
        "origin": link.origin,
        **target,
    }


def decide_link(
    session: Session,
    link_id: uuid.UUID,
    *,
    tenant: Tenant,
    decision: Literal["approve", "reject"],
    actor: str,
    data_dir: Path,
) -> RequestLink:
    link = session.get(RequestLink, link_id)
    if link is None or link.request.request_list.tenant_id != tenant.id:
        raise LookupError("No such link.")
    new = "approved" if decision == "approve" else "rejected"
    if link.status == new:
        raise RequestProblem(f"This link is already {new}.")
    previous = link.status
    link.status = new
    link.decided_by = actor
    link.decided_at = utcnow()
    ledger.append(
        session,
        entry_type="request.decided",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={**_link_payload(link), "decision": decision, "previousStatus": previous},
    )
    session.commit()
    return link


def add_link(
    session: Session,
    request_id: uuid.UUID,
    *,
    tenant: Tenant,
    actor: str,
    data_dir: Path,
    framework_key: str | None = None,
    control_ref: str | None = None,
    evidence_id: uuid.UUID | None = None,
) -> RequestLink:
    """The owner links a control or a document to a request (approved at once)."""
    request = session.get(EvidenceRequest, request_id)
    if request is None or request.request_list.tenant_id != tenant.id:
        raise LookupError("No such request.")
    link = RequestLink(
        request_id=request.id,
        origin="owner",
        status="approved",
        decided_by=actor,
        decided_at=utcnow(),
        reason="Linked by the owner.",
    )
    if evidence_id is not None:
        document = session.get(EvidenceItem, evidence_id)
        if document is None or document.tenant_id != tenant.id or not document.artifact_sha256:
            raise RequestProblem("No such document for this tenant.")
        link.evidence_id = document.id
        duplicate = [x for x in request.links if x.evidence_id == document.id]
    elif framework_key and control_ref:
        control = session.scalar(
            select(Control)
            .join(Framework)
            .where(Framework.key == framework_key, Control.ref == control_ref)
        )
        if control is None:
            raise RequestProblem(f"{framework_key} has no control {control_ref!r}.")
        link.control_id = control.id
        duplicate = [x for x in request.links if x.control_id == control.id]
    else:
        raise RequestProblem("Link a control (framework and reference) or a document.")
    if duplicate:
        raise RequestProblem(
            f"That's already linked to request {request.ref} ({duplicate[0].status})."
        )
    session.add(link)
    session.flush()
    session.refresh(link)
    ledger.append(
        session,
        entry_type="request.decided",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={**_link_payload(link), "decision": "approve", "previousStatus": None},
    )
    session.commit()
    return link


# ------------------------------------------------------------------ answering


@dataclass(frozen=True)
class LinkView:
    id: str
    kind: Literal["control", "document"]
    origin: str
    status: str
    reason: str
    label: str
    detail: str
    has_evidence: bool
    framework: str | None = None
    control_ref: str | None = None
    control_status: str | None = None
    stale: bool = False
    evidence_id: str | None = None
    artifact_sha256: str | None = None


@dataclass(frozen=True)
class RequestView:
    id: str
    position: int
    ref: str
    text: str
    hint: str | None
    due: date | None
    status: RequestStatus
    reason: str
    links: list[LinkView] = field(default_factory=list)


@dataclass(frozen=True)
class ListView:
    id: str
    title: str
    auditor: str | None
    framework: str | None
    source_file: str
    source_sha256: str
    created_at: datetime
    at: datetime
    requests: list[RequestView]

    @property
    def counts(self) -> dict[str, int]:
        counts = dict.fromkeys(REQUEST_LABELS, 0)
        for request in self.requests:
            counts[request.status] += 1
        return counts


def request_status(links: Sequence[LinkView]) -> tuple[RequestStatus, str]:
    """Provided / Partial / Missing from the approved links, with a one-line reason."""
    approved = [link for link in links if link.status == "approved"]
    if not approved:
        pending = sum(1 for link in links if link.status == "pending")
        hint = f" {pending} suggestion(s) are waiting for review." if pending else ""
        return "missing", "Nothing is linked yet." + hint
    with_evidence = [link for link in approved if link.has_evidence]
    if not with_evidence:
        return "missing", "Nothing linked has current evidence."
    if len(with_evidence) == len(approved):
        return "provided", f"{len(approved)} linked item(s), all with current evidence."
    gaps = ", ".join(link.label for link in approved if not link.has_evidence)
    return "partial", f"Missing or stale evidence for: {gaps}."


def answer(session: Session, request_list: RequestList, at: datetime | None = None) -> ListView:
    """The list with each request's status at ``at`` (default now)."""
    at = at or datetime.now(UTC)
    tenant = session.get(Tenant, request_list.tenant_id)
    if tenant is None:  # the foreign key makes this impossible
        raise LookupError("The request list's tenant is missing.")
    requests = list(request_list.requests)
    controls = {
        link.control.id: link.control
        for request in requests
        for link in request.links
        if link.control is not None
    }
    dockets = {d.control.id: d for d in build_dockets(session, tenant, list(controls.values()), at)}
    views = []
    for request in requests:
        links = []
        for link in request.links:
            if link.control is not None:
                docket = dockets[link.control.id]
                status = docket.status
                links.append(
                    LinkView(
                        id=str(link.id),
                        kind="control",
                        origin=link.origin,
                        status=link.status,
                        reason=link.reason,
                        label=f"{link.control.framework.key} {link.control.ref}",
                        detail=STATUS_LABELS[status.status] + (" (stale)" if status.stale else ""),
                        has_evidence=status.status != "no_evidence" and not status.stale,
                        framework=link.control.framework.key,
                        control_ref=link.control.ref,
                        control_status=status.status,
                        stale=status.stale,
                    )
                )
            elif link.evidence is not None:
                evidence = link.evidence
                links.append(
                    LinkView(
                        id=str(link.id),
                        kind="document",
                        origin=link.origin,
                        status=link.status,
                        reason=link.reason,
                        label=evidence.title,
                        detail=f"Attached {evidence.collected_at.date().isoformat()}",
                        has_evidence=True,
                        evidence_id=str(evidence.id),
                        artifact_sha256=evidence.artifact_sha256,
                    )
                )
        status_value, reason = request_status(links)
        views.append(
            RequestView(
                id=str(request.id),
                position=request.position,
                ref=request.ref,
                text=request.text_redacted,
                hint=request.hint_redacted,
                due=request.due_on,
                status=status_value,
                reason=reason,
                links=links,
            )
        )
    return ListView(
        id=str(request_list.id),
        title=request_list.title,
        auditor=request_list.auditor_redacted,
        framework=request_list.framework_key,
        source_file=request_list.source_file,
        source_sha256=request_list.source_sha256,
        created_at=request_list.created_at,
        at=at,
        requests=views,
    )


EXPORT_HEADER: Final = (
    "Request ID",
    "Request",
    "Status",
    "Why",
    "Controls (status)",
    "Documents (SHA-256)",
    "Due",
)


def answered_table(view: ListView) -> list[list[str]]:
    table = [list(EXPORT_HEADER)]
    for request in view.requests:
        approved = [link for link in request.links if link.status == "approved"]
        table.append(
            [
                request.ref,
                request.text,
                REQUEST_LABELS[request.status],
                request.reason,
                "; ".join(f"{x.label} ({x.detail})" for x in approved if x.kind == "control"),
                "; ".join(
                    f"{x.label} ({(x.artifact_sha256 or '')[:16]})"
                    for x in approved
                    if x.kind == "document"
                ),
                request.due.isoformat() if request.due else "",
            ]
        )
    return table


def export(view: ListView, fmt: Literal["csv", "xlsx"]) -> bytes:
    table = answered_table(view)
    if fmt == "csv":
        return write_table_csv(table)
    counts = view.counts
    about = [
        [f"{view.title}: answered evidence request list"],
        [f"Statuses as of {view.at.isoformat(timespec='minutes')} (UTC)."],
        [
            f"{counts['provided']} provided, {counts['partial']} partial, "
            f"{counts['missing']} missing."
        ],
        ["Provided: every linked item has current evidence. Partial: some do. Missing: none."],
        ["A control's own status is shown next to it; a failing control is still evidence."],
        [f"Source file: {view.source_file} (SHA-256 {view.source_sha256})."],
        ["Generated by Adjudicator. Names and identifiers are redacted."],
    ]
    return write_table_xlsx(
        table, sheet="Requests", widths=(12, 60, 11, 40, 40, 40, 12), about=about
    )


def lists_for(session: Session, tenant: Tenant) -> list[RequestList]:
    return list(
        session.scalars(
            select(RequestList)
            .where(RequestList.tenant_id == tenant.id)
            .order_by(RequestList.created_at.desc())
        )
    )
