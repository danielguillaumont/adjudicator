"""Dockets (a control and its evidence), rulings, exceptions and manual evidence.

Database access lives here; the rules live in the pure ``status`` and
``reviews`` modules. Every write appends a ledger entry in the same transaction.
"""

from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final, Literal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from adjudicator import documents_store, ledger, witnesses
from adjudicator.artifacts import store_artifact
from adjudicator.config import get_settings
from adjudicator.models import (
    MAX_EXCEPTION_DAYS,
    RULING_DECISIONS,
    Artifact,
    Check,
    CheckResult,
    CollectionRun,
    Control,
    ControlException,
    EvidenceItem,
    Framework,
    Mapping,
    Ruling,
    Tenant,
    utcnow,
)
from adjudicator.reviews import ReviewedSnapshot, ReviewState, review_state
from adjudicator.status import (
    ActiveException,
    CheckEvidence,
    ControlStatus,
    Disagreement,
    ManualEvidence,
    compute_status,
    control_disagreements,
    describe_changes,
    evidence_fingerprint,
    outcome_since,
    relevant_checks,
)

MAX_NOTE: Final = 2000
MAX_TITLE: Final = 200
MAX_OWNER: Final = 200
MAX_RULING_FRESHNESS_DAYS: Final = 365
MAX_EVIDENCE_BYTES: Final = 20 * 1024 * 1024
HISTORY_LIMIT: Final = 30

PDF_MAGIC: Final = b"%PDF-"
PNG_MAGIC: Final = b"\x89PNG\r\n\x1a\n"

ExceptionState = Literal["active", "expired", "scheduled"]


class DocketProblem(ValueError):
    """A request that can't be met; the message is safe to show."""


class NotFound(DocketProblem):
    pass


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


# ------------------------------------------------------------------ lookups


def resolve_tenant(session: Session, tenant_id: uuid.UUID | None) -> Tenant:
    if tenant_id is not None:
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise NotFound("That tenant doesn't exist. Pick one from the tenant list.")
        return tenant
    # Without tenantId, the first tenant by name: the same default as the overview and
    # the web app's tenant switcher (ADR 0020). The web app always sends tenantId.
    tenant = session.scalar(select(Tenant).order_by(Tenant.display_name, Tenant.id).limit(1))
    if tenant is None:
        raise NotFound("No tenant yet. Import a ScubaGear or Maester run first.")
    return tenant


def get_framework(session: Session, key: str) -> Framework:
    framework = session.scalar(select(Framework).where(Framework.key == key))
    if framework is None:
        raise NotFound(f"There is no framework '{key}'. Run `adj catalog sync` to load catalogs.")
    return framework


def get_control(session: Session, framework: Framework, ref: str) -> Control:
    control = session.scalar(
        select(Control).where(Control.framework_id == framework.id, Control.ref == ref)
    )
    if control is None:
        raise NotFound(f"{framework.name} has no control '{ref}'.")
    return control


@dataclass(frozen=True)
class LatestResult:
    result: CheckResult
    run: CollectionRun

    def evidence(self) -> CheckEvidence:
        return CheckEvidence(
            self.result.check_ref,
            self.result.outcome,
            self.run.executed_at,
            str(self.result.id),
        )


def latest_results(
    session: Session, tenant_id: uuid.UUID, check_refs: Iterable[str], at: datetime
) -> dict[str, LatestResult]:
    """Each check's newest result in a run executed at or before ``at``."""
    refs = sorted(set(check_refs))
    if not refs:
        return {}
    newest = (
        select(CheckResult.check_ref, func.max(CollectionRun.executed_at).label("newest"))
        .join(CollectionRun, CheckResult.run_id == CollectionRun.id)
        .where(
            CollectionRun.tenant_id == tenant_id,
            CollectionRun.executed_at <= at,
            CheckResult.check_ref.in_(refs),
        )
        .group_by(CheckResult.check_ref)
        .subquery()
    )
    rows = session.execute(
        select(CheckResult, CollectionRun)
        .join(CollectionRun, CheckResult.run_id == CollectionRun.id)
        .join(
            newest,
            and_(
                newest.c.check_ref == CheckResult.check_ref,
                newest.c.newest == CollectionRun.executed_at,
            ),
        )
        .where(CollectionRun.tenant_id == tenant_id)
    ).all()
    return {result.check_ref: LatestResult(result, run) for result, run in rows}


def approved_checks(
    session: Session, control_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    ids = list(control_ids)
    out: dict[uuid.UUID, list[str]] = defaultdict(list)
    if not ids:
        return out
    for control_id, check_ref in session.execute(
        select(Mapping.control_id, Mapping.check_ref)
        .where(Mapping.control_id.in_(ids), Mapping.status == "approved")
        .order_by(Mapping.check_ref)
    ):
        out[control_id].append(check_ref)
    return out


def _manual(
    session: Session, tenant_id: uuid.UUID, control_ids: Iterable[uuid.UUID], at: datetime
) -> dict[uuid.UUID, list[EvidenceItem]]:
    ids = list(control_ids)
    out: dict[uuid.UUID, list[EvidenceItem]] = defaultdict(list)
    if not ids:
        return out
    for item in session.scalars(
        select(EvidenceItem)
        .where(
            EvidenceItem.tenant_id == tenant_id,
            EvidenceItem.control_id.in_(ids),
            EvidenceItem.kind.in_(("document", "screenshot", "access_review")),
            EvidenceItem.collected_at <= at,
        )
        .order_by(EvidenceItem.collected_at)
    ):
        if item.control_id is not None:
            out[item.control_id].append(item)
    return out


def _manual_evidence(items: Iterable[EvidenceItem]) -> list[ManualEvidence]:
    return [
        ManualEvidence(i.artifact_sha256 or "", i.title, i.collected_at)
        for i in items
        if i.artifact_sha256
    ]


def exception_state(exc: ControlException, at: datetime) -> ExceptionState:
    if _aware(exc.expires_at) <= at:
        return "expired"
    if _aware(exc.starts_at) > at:
        return "scheduled"
    return "active"


def _exceptions(
    session: Session, tenant_id: uuid.UUID, control_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[ControlException]]:
    ids = list(control_ids)
    out: dict[uuid.UUID, list[ControlException]] = defaultdict(list)
    if not ids:
        return out
    for exc in session.scalars(
        select(ControlException)
        .where(ControlException.tenant_id == tenant_id, ControlException.control_id.in_(ids))
        .order_by(ControlException.expires_at.desc())
    ):
        out[exc.control_id].append(exc)
    return out


def _active(excs: Iterable[ControlException], at: datetime) -> ControlException | None:
    live = [e for e in excs if exception_state(e, at) == "active"]
    return max(live, key=lambda e: _aware(e.expires_at)) if live else None


def _rulings(
    session: Session, tenant_id: uuid.UUID, control_ids: Iterable[uuid.UUID], at: datetime
) -> dict[uuid.UUID, list[Ruling]]:
    ids = list(control_ids)
    out: dict[uuid.UUID, list[Ruling]] = defaultdict(list)
    if not ids:
        return out
    for ruling in session.scalars(
        select(Ruling)
        .where(
            Ruling.tenant_id == tenant_id,
            Ruling.control_id.in_(ids),
            Ruling.created_at <= at,
        )
        .order_by(Ruling.created_at.desc())
    ):
        out[ruling.control_id].append(ruling)
    return out


# ------------------------------------------------------------------ dockets


@dataclass
class RulingView:
    ruling: Ruling
    state: ReviewState


@dataclass
class ControlDocket:
    control: Control
    status: ControlStatus
    checks: list[str]
    latest: dict[str, LatestResult]
    manual: list[EvidenceItem]
    exceptions: list[ControlException]
    active_exception: ControlException | None
    ruling: RulingView | None
    rulings: list[Ruling] = field(default_factory=list)
    disagreements: list[Disagreement] = field(default_factory=list)
    # Latest results of checks that share a witness group with a mapped check but
    # aren't mapped to this control themselves (the Witnesses panel shows them).
    witness_latest: dict[str, LatestResult] = field(default_factory=dict)
    # Policy documents attached to the control, as evidence (v5 M4).
    documents: list[ManualEvidence] = field(default_factory=list)


def _changed_since(
    session: Session,
    tenant_id: uuid.UUID,
    ruling: Ruling,
    snapshot: list[dict[str, str | None]],
    current: list[CheckEvidence],
    at: datetime,
) -> dict[str, datetime]:
    """For checks whose outcome differs from the ruling's snapshot: when that began."""
    was = {s.get("checkRef"): s.get("outcome") for s in snapshot if s.get("kind") == "check"}
    changed = [
        c.check_ref
        for c in current
        if c.check_ref in was and was[c.check_ref] != (c.outcome if c.has_result else None)
    ]
    since: dict[str, datetime] = {}
    for ref in changed:
        rows = session.execute(
            select(CheckResult.outcome, CollectionRun.executed_at)
            .join(CollectionRun, CheckResult.run_id == CollectionRun.id)
            .where(
                CollectionRun.tenant_id == tenant_id,
                CheckResult.check_ref == ref,
                CollectionRun.executed_at > ruling.created_at,
                CollectionRun.executed_at <= at,
            )
            .order_by(CollectionRun.executed_at.desc())
        ).all()
        began = outcome_since([(o, _aware(when)) for o, when in rows])
        if began:
            since[ref] = began
    return since


def _ruling_view(
    session: Session,
    tenant_id: uuid.UUID,
    ruling: Ruling,
    current: list[CheckEvidence],
    manual: list[ManualEvidence],
    at: datetime,
) -> RulingView:
    now_fp = evidence_fingerprint(current, manual)
    snapshot = ruling.evidence_snapshot or []
    since = (
        _changed_since(session, tenant_id, ruling, snapshot, current, at)
        if now_fp.fingerprint != ruling.evidence_fingerprint
        else {}
    )
    state = review_state(
        ReviewedSnapshot(ruling.evidence_fingerprint, ruling.created_at, ruling.freshness_days),
        now_fp.fingerprint,
        now=at,
        change_description=describe_changes(snapshot, now_fp.snapshot, since),
    )
    return RulingView(ruling, state)


def build_dockets(
    session: Session, tenant: Tenant, controls: list[Control], at: datetime
) -> list[ControlDocket]:
    at = _aware(at)
    ids = [c.id for c in controls]
    checks = approved_checks(session, ids)
    witness = witnesses.load(get_settings().catalog_dir)
    groups_by_check = witness.by_check()
    mapped_refs = {ref for refs in checks.values() for ref in refs}
    latest = latest_results(session, tenant.id, mapped_refs | witness.related(mapped_refs), at)
    latest_evidence = {ref: found.evidence() for ref, found in latest.items()}
    manual = _manual(session, tenant.id, ids, at)
    docs = documents_store.evidence_for(session, tenant.id, ids, at)
    excs = _exceptions(session, tenant.id, ids)
    rulings = _rulings(session, tenant.id, ids, at)
    collected = set(
        session.scalars(
            select(CollectionRun.tool)
            .where(CollectionRun.tenant_id == tenant.id, CollectionRun.executed_at <= at)
            .distinct()
        )
    )
    dockets: list[ControlDocket] = []
    for control in controls:
        refs = relevant_checks(checks.get(control.id, []), collected, latest)
        evidence = [latest[ref].evidence() if ref in latest else CheckEvidence(ref) for ref in refs]
        items = manual.get(control.id, [])
        control_docs = docs.get(control.id, [])
        manual_ev = _manual_evidence(items) + control_docs
        active = _active(excs.get(control.id, []), at)
        disagreements = control_disagreements(
            evidence,
            groups_by_check,
            latest_evidence,
            at=at,
            freshness_days=control.freshness_days,
        )
        status = compute_status(
            evidence,
            at=at,
            freshness_days=control.freshness_days,
            manual=manual_ev,
            exception=ActiveException(active.expires_at, active.owner_name) if active else None,
            disagreements=disagreements,
        )
        related = witness.related(refs) - set(refs)
        history = rulings.get(control.id, [])
        dockets.append(
            ControlDocket(
                control=control,
                status=status,
                checks=refs,
                latest={ref: latest[ref] for ref in refs if ref in latest},
                manual=items,
                exceptions=excs.get(control.id, []),
                active_exception=active,
                ruling=_ruling_view(session, tenant.id, history[0], evidence, manual_ev, at)
                if history
                else None,
                rulings=history,
                disagreements=disagreements,
                witness_latest={ref: latest[ref] for ref in sorted(related) if ref in latest},
                documents=control_docs,
            )
        )
    return dockets


def framework_dockets(
    session: Session, tenant: Tenant, framework: Framework, at: datetime
) -> list[ControlDocket]:
    controls = list(
        session.scalars(
            select(Control)
            .where(Control.framework_id == framework.id)
            .order_by(Control.position, Control.ref)
        )
    )
    return build_dockets(session, tenant, controls, at)


@dataclass(frozen=True)
class HistoryRow:
    check_ref: str
    outcome: str
    executed_at: datetime
    run_id: uuid.UUID
    tool: str


def check_history(
    session: Session, tenant_id: uuid.UUID, check_refs: list[str], at: datetime
) -> dict[str, list[HistoryRow]]:
    """The last ``HISTORY_LIMIT`` results of each check, newest first."""
    out: dict[str, list[HistoryRow]] = {}
    for ref in check_refs:
        rows = session.execute(
            select(
                CheckResult.outcome, CollectionRun.executed_at, CollectionRun.id, CollectionRun.tool
            )
            .join(CollectionRun, CheckResult.run_id == CollectionRun.id)
            .where(
                CollectionRun.tenant_id == tenant_id,
                CheckResult.check_ref == ref,
                CollectionRun.executed_at <= at,
            )
            .order_by(CollectionRun.executed_at.desc())
            .limit(HISTORY_LIMIT)
        ).all()
        out[ref] = [
            HistoryRow(ref, o, _aware(when), run_id, tool) for o, when, run_id, tool in rows
        ]
    return out


def check_titles(session: Session, refs: Iterable[str]) -> dict[str, Check]:
    wanted = list(set(refs))
    if not wanted:
        return {}
    return {
        c.check_ref: c for c in session.scalars(select(Check).where(Check.check_ref.in_(wanted)))
    }


# ------------------------------------------------------------------ writes


def _clean(value: str, *, what: str, limit: int) -> str:
    text = (value or "").strip()
    if not text:
        raise DocketProblem(f"{what} is required.")
    if len(text) > limit:
        raise DocketProblem(f"{what} is too long ({len(text)} characters; the limit is {limit}).")
    return text


def record_ruling(
    session: Session,
    *,
    tenant: Tenant,
    framework: Framework,
    control: Control,
    decision: str,
    note: str,
    freshness_days: int,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> Ruling:
    if decision not in RULING_DECISIONS:
        raise DocketProblem("A ruling is one of: effective, ineffective, not_applicable.")
    clean_note = _clean(note, what="A note explaining the ruling", limit=MAX_NOTE)
    if not 1 <= freshness_days <= MAX_RULING_FRESHNESS_DAYS:
        raise DocketProblem(f"Freshness must be between 1 and {MAX_RULING_FRESHNESS_DAYS} days.")
    when = _aware(now or utcnow())
    (docket,) = build_dockets(session, tenant, [control], when)
    evidence = [
        docket.latest[ref].evidence() if ref in docket.latest else CheckEvidence(ref)
        for ref in docket.checks
    ]
    fp = evidence_fingerprint(evidence, _manual_evidence(docket.manual) + docket.documents)
    ruling = Ruling(
        control_id=control.id,
        tenant_id=tenant.id,
        decision=decision,
        note=clean_note,
        author=actor,
        evidence_fingerprint=fp.fingerprint,
        evidence_snapshot=fp.snapshot,
        freshness_days=freshness_days,
        created_at=when,
    )
    session.add(ruling)
    session.flush()
    ledger.append(
        session,
        entry_type="ruling.recorded",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "rulingId": str(ruling.id),
            "framework": framework.key,
            "controlRef": control.ref,
            "decision": decision,
            "evidenceFingerprint": fp.fingerprint,
            "freshnessDays": freshness_days,
            "statusAtRuling": docket.status.status,
            "noteSha256": _sha256(clean_note),
        },
    )
    session.commit()
    return ruling


def create_exception(
    session: Session,
    *,
    tenant: Tenant,
    framework: Framework,
    control: Control,
    justification: str,
    owner_name: str,
    expires_at: datetime,
    actor: str,
    data_dir: Path,
    starts_at: datetime | None = None,
    now: datetime | None = None,
    policy_key: str | None = None,
    commit: bool = True,
) -> ControlException:
    clean_reason = _clean(justification, what="A justification", limit=MAX_NOTE)
    clean_owner = _clean(owner_name, what="An owner name", limit=MAX_OWNER)
    current = _aware(now or utcnow())
    start = _aware(starts_at or current)
    expires = _aware(expires_at)
    if expires <= current:
        raise DocketProblem("The expiry date must be in the future.")
    if expires <= start:
        raise DocketProblem("The expiry date must be after the start date.")
    if expires - start > timedelta(days=MAX_EXCEPTION_DAYS):
        raise DocketProblem(
            f"An exception can last at most {MAX_EXCEPTION_DAYS} days. Renew it before it expires."
        )
    exc = ControlException(
        control_id=control.id,
        tenant_id=tenant.id,
        justification=clean_reason,
        owner_name=clean_owner,
        starts_at=start,
        expires_at=expires,
        created_at=current,
        policy_key=policy_key,
    )
    session.add(exc)
    session.flush()
    payload: dict[str, object] = {
        "exceptionId": str(exc.id),
        "framework": framework.key,
        "controlRef": control.ref,
        "startsAt": start.isoformat(),
        "expiresAt": expires.isoformat(),
        "justificationSha256": _sha256(clean_reason),
        "ownerNameSha256": _sha256(clean_owner),
    }
    if policy_key is not None:
        payload["policyKey"] = policy_key
    ledger.append(
        session,
        entry_type="exception.created",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload=payload,
    )
    if commit:
        session.commit()
    return exc


def end_exception(
    session: Session,
    exc: ControlException,
    *,
    reason: str,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> ControlException:
    """End an exception early: its expiry becomes now. Ledgered; the row is never deleted."""
    current = _aware(now or utcnow())
    if _aware(exc.expires_at) <= current:
        raise DocketProblem("This exception has already ended.")
    control = session.get(Control, exc.control_id)
    if control is None:
        raise NotFound("No such control.")
    previous = _aware(exc.expires_at)
    exc.expires_at = current
    session.flush()
    ledger.append(
        session,
        entry_type="exception.ended",
        tenant_id=exc.tenant_id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "exceptionId": str(exc.id),
            "framework": control.framework.key,
            "controlRef": control.ref,
            "endedAt": current.isoformat(),
            "wasExpiring": previous.isoformat(),
            "reason": _clean(reason, what="A reason", limit=MAX_NOTE),
            **({"policyKey": exc.policy_key} if exc.policy_key else {}),
        },
    )
    return exc


def sniff_evidence(data: bytes) -> tuple[str, str]:
    """(media type, evidence kind) from the file's own bytes, never its name."""
    if data.startswith(PDF_MAGIC):
        return "application/pdf", "document"
    if data.startswith(PNG_MAGIC):
        return "image/png", "screenshot"
    raise DocketProblem(
        "Only PDF documents and PNG screenshots can be attached. This file is neither."
    )


def add_manual_evidence(
    session: Session,
    *,
    tenant: Tenant,
    framework: Framework,
    control: Control,
    title: str,
    data: bytes,
    actor: str,
    data_dir: Path,
    now: datetime | None = None,
) -> tuple[EvidenceItem, Artifact]:
    clean_title = _clean(title, what="A title", limit=MAX_TITLE)
    if not data:
        raise DocketProblem("The file is empty.")
    if len(data) > MAX_EVIDENCE_BYTES:
        raise DocketProblem(f"The file is larger than {MAX_EVIDENCE_BYTES // (1024 * 1024)} MB.")
    media_type, kind = sniff_evidence(data)
    when = _aware(now or utcnow())
    artifact = store_artifact(session, data_dir, data, media_type)
    duplicate = session.scalar(
        select(EvidenceItem).where(
            EvidenceItem.tenant_id == tenant.id,
            EvidenceItem.control_id == control.id,
            EvidenceItem.artifact_sha256 == artifact.sha256,
        )
    )
    if duplicate is not None:
        raise DocketProblem(
            f"This file is already attached to {control.ref} as “{duplicate.title}”."
        )
    item = EvidenceItem(
        tenant_id=tenant.id,
        kind=kind,
        artifact_sha256=artifact.sha256,
        control_id=control.id,
        collected_at=when,
        title=clean_title,
        created_at=when,
    )
    session.add(item)
    session.flush()
    ledger.append(
        session,
        entry_type="document.added",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "evidenceId": str(item.id),
            "framework": framework.key,
            "controlRef": control.ref,
            "kind": kind,
            "title": clean_title,
            "artifactSha256": artifact.sha256,
            "mediaType": media_type,
            "size": len(data),
        },
    )
    session.commit()
    return item, artifact


def exceptions_overview(
    session: Session, tenant: Tenant, at: datetime
) -> list[tuple[ControlException, Control, Framework, ExceptionState]]:
    rows = session.execute(
        select(ControlException, Control, Framework)
        .join(Control, ControlException.control_id == Control.id)
        .join(Framework, Control.framework_id == Framework.id)
        .where(ControlException.tenant_id == tenant.id)
        .order_by(ControlException.expires_at.desc())
    ).all()
    at = _aware(at)
    return [(e, c, f, exception_state(e, at)) for e, c, f in rows]
