"""Policy documents: register, review, attach to controls, remind (v5 M4, ADR 0038).

Every write is ledgered in the same transaction. A document counts as manual evidence
for each control it's attached to; past its next review date it makes them Stale.
"""

from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from adjudicator import ledger
from adjudicator.alerts import Alert
from adjudicator.documents import (
    MAX_LOCATION,
    MAX_NOTE,
    MAX_OWNER,
    MAX_TITLE,
    MAX_VERSION,
    DocumentProblem,
    cadence_words,
    clean,
    review_state,
)
from adjudicator.models import (
    Control,
    Framework,
    PolicyDocument,
    PolicyDocumentControl,
    PolicyDocumentReview,
    Tenant,
    utcnow,
)
from adjudicator.status import ManualEvidence


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _controls(session: Session, refs: Sequence[tuple[str, str]]) -> list[tuple[Framework, Control]]:
    if not refs:
        raise DocumentProblem("Attach the document to at least one control.")
    found = []
    for framework_key, ref in dict.fromkeys(refs):
        row = session.execute(
            select(Framework, Control)
            .join(Control, Control.framework_id == Framework.id)
            .where(Framework.key == framework_key, Control.ref == ref)
        ).first()
        if row is None:
            raise DocumentProblem(f"{framework_key} has no control {ref!r}.")
        found.append((row[0], row[1]))
    return found


def latest_review(document: PolicyDocument, at: datetime) -> PolicyDocumentReview | None:
    reviews = [r for r in document.reviews if _aware(r.reviewed_at) <= _aware(at)]
    return max(reviews, key=lambda r: _aware(r.reviewed_at)) if reviews else None


def _review_payload(document: PolicyDocument, review: PolicyDocumentReview) -> dict[str, Any]:
    return {
        "documentId": str(document.id),
        "title": document.title,
        "reviewId": str(review.id),
        "reviewedAt": _aware(review.reviewed_at).isoformat(),
        "version": review.version,
        "reviewerSha256": _sha(review.reviewer),
        "noteSha256": _sha(review.note) if review.note else None,
        "nextReview": review_state(
            review.reviewed_at, document.review_every_days, review.reviewed_at
        )
        .next_review.date()
        .isoformat(),
    }


def register(
    session: Session,
    *,
    tenant: Tenant,
    title: str,
    owner: str,
    review_every_days: int,
    controls: Sequence[tuple[str, str]],
    last_reviewed_at: datetime,
    version: str,
    reviewer: str | None = None,
    location: str = "",
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> PolicyDocument:
    """Add a document with its most recent review (when it was last approved)."""
    when = _aware(now or utcnow())
    clean_title = clean(title, what="A title", limit=MAX_TITLE)
    if session.scalar(
        select(PolicyDocument.id).where(
            PolicyDocument.tenant_id == tenant.id, PolicyDocument.title == clean_title
        )
    ):
        raise DocumentProblem(
            f"{tenant.display_name} already has a document called “{clean_title}”."
        )
    reviewed = _aware(last_reviewed_at)
    if reviewed > when:
        raise DocumentProblem("The last review can't be in the future.")
    targets = _controls(session, controls)
    clean_owner = clean(owner, what="An owner", limit=MAX_OWNER)
    document = PolicyDocument(
        tenant_id=tenant.id,
        title=clean_title,
        owner=clean_owner,
        location=clean(location, what="A location", limit=MAX_LOCATION, required=False),
        review_every_days=review_every_days,
        created_at=when,
    )
    session.add(document)
    session.flush()
    for _framework, control in targets:
        session.add(PolicyDocumentControl(document_id=document.id, control_id=control.id))
    review = PolicyDocumentReview(
        document_id=document.id,
        reviewed_at=reviewed,
        reviewer=clean(reviewer or clean_owner, what="A reviewer", limit=MAX_OWNER),
        version=clean(version, what="A version", limit=MAX_VERSION),
        note="",
        created_at=when,
    )
    session.add(review)
    session.flush()
    session.refresh(document)
    ledger.append(
        session,
        entry_type="document.registered",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "documentId": str(document.id),
            "title": document.title,
            "ownerSha256": _sha(document.owner),
            "reviewEveryDays": document.review_every_days,
            "controls": [f"{f.key}:{c.ref}" for f, c in targets],
            "lastReview": _review_payload(document, review),
        },
    )
    session.commit()
    return document


def record_review(
    session: Session,
    document: PolicyDocument,
    *,
    reviewer: str,
    version: str,
    note: str = "",
    reviewed_at: datetime | None = None,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> PolicyDocumentReview:
    """A review (a ruling on the document): who reviewed which version, and when."""
    when = _aware(now or utcnow())
    reviewed = _aware(reviewed_at or when)
    if reviewed > when:
        raise DocumentProblem("A review can't be dated in the future.")
    last = latest_review(document, when)
    if last is not None and reviewed < _aware(last.reviewed_at):
        raise DocumentProblem(
            f"A review on {last.reviewed_at:%Y-%m-%d} is already recorded; record reviews in order."
        )
    review = PolicyDocumentReview(
        document_id=document.id,
        reviewed_at=reviewed,
        reviewer=clean(reviewer, what="A reviewer", limit=MAX_OWNER),
        version=clean(version, what="A version", limit=MAX_VERSION),
        note=clean(note, what="A note", limit=MAX_NOTE, required=False),
        created_at=when,
    )
    session.add(review)
    session.flush()
    session.refresh(document)
    ledger.append(
        session,
        entry_type="document.reviewed",
        tenant_id=document.tenant_id,
        actor=actor,
        data_dir=data_dir,
        payload=_review_payload(document, review),
    )
    session.commit()
    return review


def documents(session: Session, tenant: Tenant) -> list[PolicyDocument]:
    return list(
        session.scalars(
            select(PolicyDocument)
            .where(PolicyDocument.tenant_id == tenant.id)
            .options(
                selectinload(PolicyDocument.reviews),
                selectinload(PolicyDocument.controls)
                .selectinload(PolicyDocumentControl.control)
                .selectinload(Control.framework),
            )
            .order_by(PolicyDocument.title)
        )
    )


def get_document(session: Session, tenant: Tenant, document_id: uuid.UUID) -> PolicyDocument:
    document = session.get(PolicyDocument, document_id)
    if document is None or document.tenant_id != tenant.id:
        raise LookupError("No such document.")
    return document


def evidence_for(
    session: Session, tenant_id: uuid.UUID, control_ids: Iterable[uuid.UUID], at: datetime
) -> dict[uuid.UUID, list[ManualEvidence]]:
    """Each control's policy documents as manual evidence, as they stood at ``at``."""
    ids = list(control_ids)
    out: dict[uuid.UUID, list[ManualEvidence]] = defaultdict(list)
    if not ids:
        return out
    rows = session.execute(
        select(PolicyDocument, PolicyDocumentControl.control_id)
        .join(PolicyDocumentControl, PolicyDocumentControl.document_id == PolicyDocument.id)
        .where(PolicyDocument.tenant_id == tenant_id, PolicyDocumentControl.control_id.in_(ids))
        .options(selectinload(PolicyDocument.reviews))
    ).all()
    for document, control_id in rows:
        review = latest_review(document, at)
        if review is None:
            continue
        state = review_state(review.reviewed_at, document.review_every_days, at)
        out[control_id].append(
            ManualEvidence(
                sha256=_sha(f"policy-document:{document.id}:{review.id}"),
                title=document.title,
                collected_at=_aware(review.reviewed_at),
                review_due=state.next_review,
            )
        )
    return out


def view(document: PolicyDocument, at: datetime) -> dict[str, Any]:
    review = latest_review(document, at)
    state = review_state(review.reviewed_at, document.review_every_days, at) if review else None
    return {
        "id": str(document.id),
        "title": document.title,
        "owner": document.owner,
        "location": document.location,
        "reviewEveryDays": document.review_every_days,
        "cadence": cadence_words(document.review_every_days),
        "version": review.version if review else None,
        "state": state.state if state else None,
        "stateLabel": state.label if state else None,
        "reason": f"“{document.title}” {state.reason}." if state else None,
        "lastReviewed": state.last_reviewed.isoformat() if state else None,
        "nextReview": state.next_review.isoformat() if state else None,
        "controls": sorted(
            (
                {
                    "framework": link.control.framework.key,
                    "ref": link.control.ref,
                    "title": link.control.title,
                }
                for link in document.controls
            ),
            key=lambda c: (c["framework"], c["ref"]),
        ),
        "reviews": [
            {
                "reviewedAt": _aware(r.reviewed_at).isoformat(),
                "reviewer": r.reviewer,
                "version": r.version,
                "note": r.note,
            }
            for r in sorted(document.reviews, key=lambda r: _aware(r.reviewed_at), reverse=True)
            if _aware(r.reviewed_at) <= _aware(at)
        ],
    }


def overview(session: Session, tenant: Tenant, at: datetime) -> list[dict[str, Any]]:
    order = {"overdue": 0, "due_soon": 1, "current": 2, None: 3}
    views = [
        view(d, at)
        for d in documents(session, tenant)
        if _aware(d.created_at) <= _aware(at) or d.reviews
    ]
    return sorted(views, key=lambda v: (order[v["state"]], v["nextReview"] or "", v["title"]))


def reminder_alerts(session: Session, tenant: Tenant, at: datetime) -> list[Alert]:
    """Documents due within 30 days or overdue: one reminder for each state per due date."""
    alerts = []
    for document in documents(session, tenant):
        review = latest_review(document, at)
        if review is None:
            continue
        state = review_state(review.reviewed_at, document.review_every_days, at)
        if state.state == "current":
            continue
        alerts.append(
            Alert(
                key=f"document-review:{document.id}:{state.next_review.date().isoformat()}:{state.state}",
                kind="document_review",
                title=f"“{document.title}” {state.reason}",
                detail=(
                    f"Owner: {document.owner}. "
                    f"Reviewed {cadence_words(document.review_every_days)}; "
                    f"last reviewed {state.last_reviewed:%d %b %Y} (version {review.version})."
                ),
                link="/documents",
                occurred_at=state.next_review if state.state == "overdue" else None,
            )
        )
    return alerts


def period_view(
    session: Session, tenant: Tenant, *, start: datetime, end: datetime
) -> dict[str, Any] | None:
    """For writs: each document as it stood at the end of the period, with every review."""
    docs = [d for d in documents(session, tenant) if latest_review(d, end) is not None]
    if not docs:
        return None
    rows = []
    for document in docs:
        row = view(document, end)
        row["reviewsInPeriod"] = [
            r
            for r in row["reviews"]
            if _aware(datetime.fromisoformat(r["reviewedAt"])) >= _aware(start)
        ]
        rows.append(row)
    return {
        "schema": "adjudicator.policy-documents/1",
        "note": (
            "Policy documents with their review cadence. A document past its next review date "
            "makes the controls it supports Stale. States are as at the end of the period."
        ),
        "documents": rows,
    }
