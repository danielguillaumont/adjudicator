"""Writs (evidence packs): a signed zip of one framework's evidence for a period.

``collect`` gathers everything for one tenant, framework and period. Check
details are already redacted. Owner-written text (ruling notes, exception
justifications and owner names) is redacted here. ``render_summary``
(in ``writ_summary``) turns it into a self-contained HTML report.
``package`` signs a manifest and zips it all. ``export_writ`` does the three
and records a ``writ.exported`` ledger entry.

Layout (format ``adjudicator-writ/2``, verified by ``writ_verify``, which also
still verifies ``/1`` writs):

    manifest.json              signed: files + sha256, ledger head, public key
    summary.html               self-contained report, no external requests
    controls.json              every control: status at start and end, reasons
    controls/<ref>/results.json  redacted results of mapped checks in the period
    controls/<ref>/evidence/*  attached manual evidence (PDF/PNG)
    runs.json, documents.json, rulings.json, exceptions.json   ledger-backed indexes
    ledger/entries.jsonl       this tenant's and tenant-less entries, each with a
                               Merkle inclusion proof; other tenants' are left out
    ledger/checkpoint.json     the signed checkpoint the proofs lead to, and its
                               RFC 3161 timestamp record if there is one
    ledger/timestamp.tst       the timestamp token (only when timestamped)
    ledger/public-key.pem
    oscal/assessment-results.json  the same evidence as OSCAL 1.2.3 Assessment Results
    oscal/poam.json            OSCAL POA&M of open items and accepted risks (if any)
    raw/*.json                 only with include_raw (unredacted tool output)
    verify.py, verify.html, README.txt

See docs/adr/0010-writ-format.md and docs/adr/0025-writ-proofs.md.
"""

from __future__ import annotations

import io
import json
import logging
import re
import uuid
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adjudicator import __version__, checkpoints, merkle, oscal_export, writ_verify
from adjudicator.artifacts import read_blob
from adjudicator.branding import PRODUCT_NAME
from adjudicator.checkpoints import Checkpoint
from adjudicator.dockets import ControlDocket, check_titles, framework_dockets
from adjudicator.documents_store import period_view as documents_period_view
from adjudicator.drift import cadence, day_coverage, drift_events
from adjudicator.history import control_timelines
from adjudicator.keys import load_or_create, public_key_id, public_key_pem
from adjudicator.ledger import EntryView, append, iter_entries, stored_public_key, verify_database
from adjudicator.models import (
    Artifact,
    CheckResult,
    CollectionRun,
    Control,
    ControlException,
    EvidenceItem,
    Framework,
    LedgerEntry,
    Ruling,
    Tenant,
    utcnow,
)
from adjudicator.overview import runs_with_outcomes
from adjudicator.period import Period, PeriodProblem
from adjudicator.period import parse_period as _parse_period
from adjudicator.policy_store import period_view as policy_period_view
from adjudicator.provenance import canonical_bytes, sha256_bytes
from adjudicator.redaction import redact
from adjudicator.status import STATUS_LABELS
from adjudicator.timeline import Coverage, DayStatus

FORMAT: Final = writ_verify.FORMAT
VERIFY_HTML: Final = Path(writ_verify.__file__).with_name("writ_verify.html")
logger = logging.getLogger(__name__)
_EXTENSIONS: Final = {"application/pdf": "pdf", "image/png": "png", "application/json": "json"}
_SAFE: Final = re.compile(r"[^A-Za-z0-9._-]+")


class WritRefused(ValueError):
    """The writ can't be built. The message is safe to show and says what to do."""


# ------------------------------------------------------------------ period


def parse_period(start: str | date, end: str | date, *, today: date) -> Period:
    try:
        return _parse_period(
            start, end, today=today, too_long_hint="Export one writ per audit period."
        )
    except PeriodProblem as problem:
        raise WritRefused(str(problem)) from None


# ------------------------------------------------------------------ content


@dataclass(frozen=True)
class StatusView:
    status: str
    label: str
    stale: bool
    reasons: list[str]

    @classmethod
    def of(cls, docket: ControlDocket) -> StatusView:
        s = docket.status
        return cls(s.status, STATUS_LABELS[s.status], s.stale, [*s.reasons, *s.stale_reasons])

    def as_json(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "label": self.label,
            "stale": self.stale,
            "reasons": self.reasons,
        }


@dataclass(frozen=True)
class ToolCoverage:
    tool: str
    runs: int
    collected: int
    days: int
    usual_days: int | None
    long_gaps: tuple[tuple[date, date], ...]


@dataclass(frozen=True)
class DriftView:
    check_ref: str
    title: str
    before: str
    after: str
    regression: bool
    executed_at: datetime
    controls: list[str]


@dataclass
class ControlView:
    ref: str
    title: str
    family: str | None
    folder: str
    start: StatusView
    end: StatusView
    checks: list[str]
    result_count: int = 0
    documents: list[str] = field(default_factory=list)
    ruling: dict[str, Any] | None = None
    exception_ids: list[str] = field(default_factory=list)
    # Measured daily status over the period (only for controls with mapped checks).
    coverage: Coverage | None = None
    days: tuple[DayStatus, ...] = ()


@dataclass
class WritContent:
    tenant: Tenant
    framework: Framework
    period: Period
    status_at: datetime
    generated_at: datetime
    generated_by: str
    include_raw: bool
    key_id: str
    public_pem: str
    head_seq: int
    head_hash: str
    entries: list[dict[str, Any]]
    tree_size: int
    root_hash: str
    checkpoint_entry: dict[str, Any] | None  # None only in an unsigned preview
    timestamp_entry: dict[str, Any] | None
    timestamp_token: bytes | None
    controls: list[ControlView]
    results: dict[str, list[dict[str, Any]]]
    runs: list[dict[str, Any]]
    documents: list[dict[str, Any]]
    rulings: list[dict[str, Any]]
    exceptions: list[dict[str, Any]]
    coverage: list[ToolCoverage]
    drift: list[DriftView]
    files: dict[str, bytes] = field(default_factory=dict)  # evidence and raw files
    # Answered evidence request lists for the tenant, as of status_at (v3 M6).
    request_lists: list[Any] = field(default_factory=list)
    # Workload identity assessments from the tenant's latest identity snapshot taken by
    # the end of the period (v4 M1); None if there's no snapshot.
    workloads: dict[str, Any] | None = None
    tier0: dict[str, Any] | None = None
    sod: dict[str, Any] | None = None
    review_quality: list[dict[str, Any]] = field(default_factory=list)
    conditional_access: dict[str, Any] | None = None
    posture: dict[str, Any] | None = None
    policy: dict[str, Any] | None = None
    policy_documents: dict[str, Any] | None = None

    @property
    def omitted_count(self) -> int:
        """Entries in the checkpointed tree that this writ leaves out (other tenants')."""
        return self.tree_size - len(self.entries)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _iso(value: datetime) -> str:
    return _aware(value).astimezone(UTC).isoformat()


def _folder(ref: str, used: set[str]) -> str:
    base = _SAFE.sub("_", ref).strip("._") or "control"
    name, n = base, 2
    while name in used:
        name, n = f"{base}-{n}", n + 1
    used.add(name)
    return name


def _slug(text: str) -> str:
    return (_SAFE.sub("-", text).strip("-.").lower() or "evidence")[:60]


def _ledger_index(
    session: Session, tenant: Tenant, entry_type: str, id_field: str
) -> dict[str, int]:
    rows = session.execute(
        select(LedgerEntry.seq, LedgerEntry.payload).where(
            LedgerEntry.entry_type == entry_type, LedgerEntry.tenant_id == tenant.id
        )
    ).all()
    return {str(payload.get(id_field)): seq for seq, payload in rows}


def _entry_json(entry: EntryView) -> dict[str, Any]:
    return {
        "seq": entry.seq,
        "tenantId": entry.tenant_id,
        "type": entry.entry_type,
        "actor": entry.actor,
        "createdAt": _iso(entry.created_at),
        "payload": entry.payload,
        "payloadSha256": entry.payload_sha256,
        "prevHash": entry.prev_hash,
        "entryHash": entry.entry_hash,
        "signature": entry.signature,
    }


def _redacted(text: str, salt: str) -> tuple[str, bool]:
    clean = redact(text, salt)
    return clean, clean != text


def _seq(index: dict[str, int], key: str, what: str) -> int:
    if key not in index:
        raise WritRefused(
            f"{what} has no entry in the ledger, so it can't go in a writ. "
            "Run `adj ledger verify` and check the database."
        )
    return index[key]


@dataclass(frozen=True)
class _Proven:
    entries: list[dict[str, Any]]
    tree_size: int
    root_hash: str
    checkpoint_entry: dict[str, Any] | None
    timestamp_entry: dict[str, Any] | None
    timestamp_token: bytes | None


def _current_checkpoint(session: Session) -> Checkpoint | None:
    """The latest checkpoint, if nothing but checkpoints and timestamps came after the
    entries it covers."""
    latest = checkpoints.all_checkpoints(session)
    if not latest:
        return None
    head = latest[-1]
    later = session.scalar(
        select(func.count())
        .select_from(LedgerEntry)
        .where(
            LedgerEntry.seq > head.tree_size,
            LedgerEntry.entry_type.not_in([checkpoints.CHECKPOINT, checkpoints.TIMESTAMPED]),
        )
    )
    return head if not later else None


def _proven_entries(
    session: Session,
    data_dir: Path,
    tenant: Tenant,
    checkpoint: Checkpoint | None,
    head_seq: int,
) -> _Proven:
    checkpoint = checkpoint or _current_checkpoint(session)
    size = checkpoint.tree_size if checkpoint else head_seq
    views = [entry for entry in iter_entries(session) if entry.seq <= size]
    tree = merkle.Tree([merkle.leaf_hash(entry.entry_hash) for entry in views])
    root = tree.root().hex()
    if checkpoint is not None and root != checkpoint.root_hash:
        raise WritRefused(
            f"Checkpoint {checkpoint.seq} doesn't match the ledger. Run `adj ledger verify`."
        )
    mine = (None, str(tenant.id))
    entries = [
        {**_entry_json(entry), "proof": [p.hex() for p in tree.inclusion_proof(entry.seq - 1)]}
        for entry in views
        if entry.tenant_id in mine
    ]
    if checkpoint is None:
        return _Proven(entries, size, root, None, None, None)
    by_seq = {
        e.seq: e
        for e in iter_entries(session)
        if e.seq == checkpoint.seq
        or (
            e.entry_type == checkpoints.TIMESTAMPED
            and e.payload.get("checkpointSeq") == checkpoint.seq
        )
    }
    stamp = next((e for s, e in sorted(by_seq.items()) if s != checkpoint.seq), None)
    token = None
    if stamp is not None:
        artifact = session.get(Artifact, stamp.payload["artifactSha256"])
        if artifact is None:
            raise WritRefused(f"The timestamp token for entry {stamp.seq} is missing.")
        token = read_blob(data_dir, artifact)
    return _Proven(
        entries,
        size,
        root,
        _entry_json(by_seq[checkpoint.seq]),
        _entry_json(stamp) if stamp else None,
        token,
    )


def _identity_snapshot(session: Session, tenant: Tenant, at: datetime) -> Any:
    from adjudicator.models import IdentitySnapshot

    return session.scalar(
        select(IdentitySnapshot)
        .where(IdentitySnapshot.tenant_id == tenant.id, IdentitySnapshot.taken_at <= at)
        .order_by(IdentitySnapshot.taken_at.desc())
        .limit(1)
    )


def _snapshot_header(snapshot: Any) -> dict[str, Any]:
    return {
        "snapshotTakenAt": _iso(snapshot.taken_at),
        "snapshotArtifactSha256": snapshot.artifact_sha256,
    }


def _workloads(session: Session, tenant: Tenant, at: datetime) -> dict[str, Any] | None:
    from adjudicator.workload_store import as_json, assess_snapshot

    snapshot = _identity_snapshot(session, tenant, at)
    if snapshot is None:
        return None
    assessments = assess_snapshot(session, snapshot, tenant.redaction_salt)
    return _snapshot_header(snapshot) | {"workloads": [as_json(a) for a in assessments]}


def _tier0(session: Session, tenant: Tenant, at: datetime) -> dict[str, Any] | None:
    from adjudicator.tier0_store import as_json, snapshot_paths

    snapshot = _identity_snapshot(session, tenant, at)
    if snapshot is None:
        return None
    paths = snapshot_paths(session, snapshot, tenant.redaction_salt)
    return _snapshot_header(snapshot) | {"paths": [as_json(p) for p in paths]}


def _sod(session: Session, tenant: Tenant, at: datetime) -> dict[str, Any] | None:
    from adjudicator.config import get_settings
    from adjudicator.sod import RuleProblem
    from adjudicator.sod_store import match_json, rule_json, rules_for, snapshot_matches

    snapshot = _identity_snapshot(session, tenant, at)
    if snapshot is None:
        return None
    try:
        rules = rules_for(get_settings())
    except RuleProblem as problem:
        raise WritRefused(f"A separation-of-duties rule can't be used: {problem}") from problem
    matches = snapshot_matches(session, snapshot, tenant.redaction_salt, rules)
    return _snapshot_header(snapshot) | {
        "rules": [rule_json(r) for r in rules],
        "matches": [match_json(m) for m in matches],
    }


def _conditional_access(
    session: Session, data_dir: Path, tenant: Tenant, start: datetime, end: datetime
) -> dict[str, Any] | None:
    """Policies in force at the end of the period, and every change seen within it (v5 M1)."""
    from adjudicator.ca_store import content, view
    from adjudicator.conditional_access import diff
    from adjudicator.models import CaSnapshot

    rows = list(
        session.scalars(
            select(CaSnapshot)
            .where(CaSnapshot.tenant_id == tenant.id, CaSnapshot.taken_at <= end)
            .order_by(CaSnapshot.taken_at)
        )
    )
    if not rows:
        return None
    changes: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for snapshot in rows:
        document = content(session, data_dir, snapshot)
        if previous is not None and _aware(snapshot.taken_at) >= start:
            for change in diff(previous["policies"], document["policies"]):
                changes.append({"seenAt": _iso(snapshot.taken_at), **change})
        previous = document
    last = rows[-1]
    return {
        "snapshotTakenAt": _iso(last.taken_at),
        "snapshotArtifactSha256": last.artifact_sha256,
        "policies": view(content(session, data_dir, last)),
        "changes": changes,
    }


def _posture(
    session: Session, data_dir: Path, tenant: Tenant, start: datetime, end: datetime
) -> dict[str, Any] | None:
    """Authentication methods at the end of the period with its changes, and Secure Score days."""
    from adjudicator.models import AuthMethodsSnapshot, SecureScoreDay
    from adjudicator.posture import diff_methods, render_method, score_text
    from adjudicator.posture_store import auth_content

    snapshots = list(
        session.scalars(
            select(AuthMethodsSnapshot)
            .where(AuthMethodsSnapshot.tenant_id == tenant.id, AuthMethodsSnapshot.taken_at <= end)
            .order_by(AuthMethodsSnapshot.taken_at)
        )
    )
    first, last = start.date().isoformat(), end.date().isoformat()
    days = list(
        session.scalars(
            select(SecureScoreDay)
            .where(
                SecureScoreDay.tenant_id == tenant.id,
                SecureScoreDay.day >= first,
                SecureScoreDay.day <= last,
            )
            .order_by(SecureScoreDay.day)
        )
    )
    if not snapshots and not days:
        return None
    methods: dict[str, Any] | None = None
    if snapshots:
        changes: list[dict[str, Any]] = []
        previous: dict[str, Any] | None = None
        for snapshot in snapshots:
            document = auth_content(session, data_dir, snapshot)
            if previous is not None and _aware(snapshot.taken_at) >= start:
                lines = diff_methods(previous, document)
                if lines:
                    changes.append({"seenAt": _iso(snapshot.taken_at), "lines": lines})
            previous = document
        if previous is None:  # snapshots is non-empty, so this can't happen
            raise LookupError("No authentication methods snapshot to report.")
        methods = {
            "snapshotTakenAt": _iso(snapshots[-1].taken_at),
            "methods": [render_method(m) for m in previous["methods"]],
            "changes": changes,
        }
    return {
        "authenticationMethods": methods,
        "secureScore": {
            "note": "Microsoft's own score, as reported; not an Adjudicator status.",
            "days": [{"day": d.day, "current": d.current_score, "max": d.max_score} for d in days],
            "latest": score_text(days[-1].current_score, days[-1].max_score) if days else None,
        },
    }


def _review_quality(
    session: Session, data_dir: Path, tenant: Tenant, start: datetime, end: datetime
) -> list[dict[str, Any]]:
    """Access reviews completed in the period, with the quality summary frozen in their report."""
    import json as _json

    from adjudicator.models import ReviewCampaign

    rows: list[dict[str, Any]] = []
    campaigns = session.scalars(
        select(ReviewCampaign)
        .where(ReviewCampaign.tenant_id == tenant.id, ReviewCampaign.status == "completed")
        .order_by(ReviewCampaign.completed_at)
    )
    for campaign in campaigns:
        if campaign.completed_at is None or not campaign.report_sha256:
            continue
        done = campaign.completed_at
        done = done if done.tzinfo else done.replace(tzinfo=UTC)
        if not start <= done <= end:
            continue
        artifact = session.get(Artifact, campaign.report_sha256)
        if artifact is None:
            continue
        report = _json.loads(read_blob(data_dir, artifact))
        quality = report.get("quality") or {}
        rows.append(
            {
                "name": campaign.name,
                "completedAt": _iso(done),
                "reportSha256": campaign.report_sha256,
                "items": len(report.get("items") or []),
                "rubberStamps": len(quality.get("rubberStamps") or []),
                "streaks": len(quality.get("streaks") or {}),
                "qualityRecorded": bool(quality),
            }
        )
    return rows


def _request_lists(session: Session, tenant: Tenant, at: datetime) -> list[Any]:
    from adjudicator.request_lists import answer, lists_for

    # Auditors usually send their list after the period ends, so every list is included,
    # answered with the evidence as it stood at the end of the period.
    return [answer(session, rl, at) for rl in lists_for(session, tenant)]


def collect(
    session: Session,
    *,
    data_dir: Path,
    tenant: Tenant,
    framework: Framework,
    period: Period,
    include_raw: bool = False,
    actor: str = "owner",
    now: datetime | None = None,
    checkpoint: Checkpoint | None = None,
) -> WritContent:
    """Gather everything a writ contains. Reads only; records nothing.

    ``checkpoint`` is the one the entry proofs lead to; ``export_writ`` makes it just
    before. Without one (the unsigned preview) the latest current checkpoint is used,
    or an unsigned tree over every entry if there isn't one."""
    now = _aware(now or utcnow())
    report = verify_database(session, data_dir, check_artifacts=False)
    if not report.ok:
        raise WritRefused(f"The ledger doesn't verify, so no writ can be signed: {report.message}")
    if report.head_seq is None or report.head_hash is None:
        raise WritRefused("The ledger is empty. Import results before exporting a writ.")
    public = stored_public_key(data_dir)
    if public is None:  # verify_database already refused this case
        raise WritRefused("The ledger signing key is missing. Restore data/keys from a backup.")

    status_at = min(period.end_at - timedelta(microseconds=1), now)
    start_dockets = {
        d.control.id: d for d in framework_dockets(session, tenant, framework, period.start_at)
    }
    end_dockets = framework_dockets(session, tenant, framework, status_at)
    salt = tenant.redaction_salt

    # Runs and results inside the period.
    runs = list(
        session.scalars(
            select(CollectionRun)
            .where(
                CollectionRun.tenant_id == tenant.id,
                CollectionRun.executed_at >= period.start_at,
                CollectionRun.executed_at < period.end_at,
                CollectionRun.executed_at <= now,
            )
            .order_by(CollectionRun.executed_at)
        )
    )
    run_by_id = {run.id: run for run in runs}
    mapped = {ref for d in end_dockets for ref in d.checks}
    titles = {ref: c.title for ref, c in check_titles(session, mapped).items()}
    results_by_ref: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if run_by_id and mapped:
        for r in session.scalars(
            select(CheckResult).where(
                CheckResult.run_id.in_(list(run_by_id)), CheckResult.check_ref.in_(sorted(mapped))
            )
        ):
            run = run_by_id[r.run_id]
            results_by_ref[r.check_ref].append(
                {
                    "runId": str(run.id),
                    "tool": run.tool,
                    "executedAt": _iso(run.executed_at),
                    "checkRef": r.check_ref,
                    "title": titles.get(r.check_ref, r.check_ref),
                    "outcome": r.outcome,
                    "severity": r.severity,
                    "detailsRedacted": r.details_redacted,
                    "originalOutcome": r.original_outcome,
                    "override": r.override,
                    "overrideNoteRedacted": r.override_note_redacted,
                }
            )
    for rows in results_by_ref.values():
        rows.sort(key=lambda row: row["executedAt"])

    run_seq = _ledger_index(session, tenant, "run.imported", "runId")
    files: dict[str, bytes] = {}
    run_rows: list[dict[str, Any]] = []
    for run in runs:
        row: dict[str, Any] = {
            "runId": str(run.id),
            "tool": run.tool,
            "toolVersion": run.tool_version,
            "executedAt": _iso(run.executed_at),
            "artifactSha256": run.artifact_sha256,
            "ledgerSeq": _seq(run_seq, str(run.id), f"Run {run.id}"),
            "rawPath": None,
        }
        if include_raw:
            artifact = session.get(Artifact, run.artifact_sha256)
            if artifact is None:
                raise WritRefused(f"The raw file for run {run.id} is missing from the database.")
            stamp = _aware(run.executed_at).strftime("%Y%m%dT%H%M%SZ")
            path = f"raw/{run.tool}-{stamp}-{run.artifact_sha256[:12]}.json"
            try:
                files[path] = read_blob(data_dir, artifact)
            except (OSError, ValueError) as error:
                raise WritRefused(f"The raw file for run {run.id} can't be read: {error}") from None
            row["rawPath"] = path
        run_rows.append(row)

    # Controls, their documents, rulings and exceptions.
    doc_seq = _ledger_index(session, tenant, "document.added", "evidenceId")
    ruling_seq = _ledger_index(session, tenant, "ruling.recorded", "rulingId")
    exc_seq = _ledger_index(session, tenant, "exception.created", "exceptionId")
    used: set[str] = set()
    controls: list[ControlView] = []
    results: dict[str, list[dict[str, Any]]] = {}
    documents: list[dict[str, Any]] = []
    rulings: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []
    timelines = control_timelines(
        session, tenant, [d.control for d in end_dockets], period, now=now
    )
    for docket in end_dockets:
        control = docket.control
        start = start_dockets[control.id]
        view = ControlView(
            ref=control.ref,
            title=control.title,
            family=control.family,
            folder=_folder(control.ref, used),
            start=StatusView.of(start),
            end=StatusView.of(docket),
            checks=list(docket.checks),
        )
        if docket.checks:
            view.coverage = timelines[control.id].coverage
            view.days = timelines[control.id].days
        rows = [row for ref in docket.checks for row in results_by_ref.get(ref, [])]
        if rows:
            results[f"controls/{view.folder}/results.json"] = rows
            view.result_count = len(rows)
        for item in docket.manual:
            documents.append(_document(session, data_dir, item, view, doc_seq, files))
        for ruling in docket.rulings:
            in_force = docket.ruling is not None and docket.ruling.ruling.id == ruling.id
            if in_force or _aware(ruling.created_at) >= period.start_at:
                rulings.append(
                    _ruling(ruling, control, salt, ruling_seq, docket if in_force else None)
                )
        if docket.ruling is not None:
            current = docket.ruling
            view.ruling = {
                "decision": current.ruling.decision,
                "createdAt": _iso(current.ruling.created_at),
                "state": current.state.status,
                "reasons": [reason.message for reason in current.state.reasons],
            }
        for exc in docket.exceptions:
            if _aware(exc.starts_at) < period.end_at and _aware(exc.expires_at) > period.start_at:
                exceptions.append(_exception(exc, control, salt, exc_seq, status_at))
                view.exception_ids.append(str(exc.id))
        controls.append(view)
    documents = [d for d in documents if d]

    # Collection coverage and check changes, inside the period.
    coverage = []
    present = {r.tool for r in runs}
    for tool in ("maester", "scubagear", *(t for t in ("prowler", "tcm") if t in present)):
        times = [_aware(r.executed_at) for r in runs if r.tool == tool]
        cov = day_coverage(times, end=status_at, days=(status_at.date() - period.start).days + 1)
        rhythm = cadence(
            [t.astimezone(UTC).date() for t in times], start=period.start, end=status_at.date()
        )
        coverage.append(
            ToolCoverage(
                tool, len(times), cov.collected, cov.days, rhythm.usual_days, rhythm.long_gaps
            )
        )
    controls_by_ref: dict[str, list[str]] = defaultdict(list)
    for view in controls:
        for ref in view.checks:
            controls_by_ref[ref].append(view.ref)
    drift = [
        DriftView(
            e.check_ref,
            titles.get(e.check_ref, e.check_ref),
            e.before,
            e.after,
            e.is_regression,
            e.executed_at,
            controls_by_ref[e.check_ref],
        )
        for e in drift_events(runs_with_outcomes(session, runs))
        if e.check_ref in mapped
    ]

    proven = _proven_entries(session, data_dir, tenant, checkpoint, report.head_seq)
    return WritContent(
        tenant=tenant,
        framework=framework,
        period=period,
        status_at=status_at,
        generated_at=now,
        generated_by=actor,
        include_raw=include_raw,
        key_id=public_key_id(public),
        public_pem=public_key_pem(public),
        head_seq=report.head_seq,
        head_hash=report.head_hash,
        entries=proven.entries,
        tree_size=proven.tree_size,
        root_hash=proven.root_hash,
        checkpoint_entry=proven.checkpoint_entry,
        timestamp_entry=proven.timestamp_entry,
        timestamp_token=proven.timestamp_token,
        request_lists=_request_lists(session, tenant, status_at),
        workloads=_workloads(session, tenant, status_at),
        tier0=_tier0(session, tenant, status_at),
        sod=_sod(session, tenant, status_at),
        review_quality=_review_quality(session, data_dir, tenant, period.start_at, status_at),
        posture=_posture(session, data_dir, tenant, period.start_at, status_at),
        policy=policy_period_view(
            session, tenant, data_dir, start=period.start_at, end=status_at, now=status_at
        ),
        policy_documents=documents_period_view(
            session, tenant, start=period.start_at, end=status_at
        ),
        conditional_access=_conditional_access(
            session, data_dir, tenant, period.start_at, status_at
        ),
        controls=controls,
        results=results,
        runs=run_rows,
        documents=documents,
        rulings=rulings,
        exceptions=exceptions,
        coverage=coverage,
        drift=drift,
        files=files,
    )


def _document(
    session: Session,
    data_dir: Path,
    item: EvidenceItem,
    view: ControlView,
    index: dict[str, int],
    files: dict[str, bytes],
) -> dict[str, Any]:
    artifact = session.get(Artifact, item.artifact_sha256) if item.artifact_sha256 else None
    if artifact is None:
        return {}
    ext = _EXTENSIONS.get(artifact.media_type, "bin")
    path = f"controls/{view.folder}/evidence/{artifact.sha256[:12]}-{_slug(item.title)}.{ext}"
    try:
        files[path] = read_blob(data_dir, artifact)
    except (OSError, ValueError) as error:
        raise WritRefused(f"The evidence file {item.title!r} can't be read: {error}") from None
    view.documents.append(path)
    return {
        "evidenceId": str(item.id),
        "ledgerSeq": _seq(index, str(item.id), f"The evidence file {item.title!r}"),
        "controlRef": view.ref,
        "title": item.title,
        "collectedAt": _iso(item.collected_at),
        "mediaType": artifact.media_type,
        "artifactSha256": artifact.sha256,
        "path": path,
    }


def _ruling(
    ruling: Ruling,
    control: Control,
    salt: str,
    index: dict[str, int],
    docket: ControlDocket | None,
) -> dict[str, Any]:
    note, note_redacted = _redacted(ruling.note, salt)
    row: dict[str, Any] = {
        "rulingId": str(ruling.id),
        "ledgerSeq": _seq(index, str(ruling.id), f"The ruling on {control.ref}"),
        "controlRef": control.ref,
        "decision": ruling.decision,
        "note": note,
        "noteRedacted": note_redacted,
        "author": ruling.author,
        "createdAt": _iso(ruling.created_at),
        "freshnessDays": ruling.freshness_days,
        "inForceAtEnd": docket is not None,
    }
    if docket is not None and docket.ruling is not None:
        row["stateAtEnd"] = docket.ruling.state.status
        row["staleReasons"] = [r.message for r in docket.ruling.state.reasons]
    return row


def _exception(
    exc: ControlException, control: Control, salt: str, index: dict[str, int], at: datetime
) -> dict[str, Any]:
    justification, j_redacted = _redacted(exc.justification, salt)
    owner, o_redacted = _redacted(exc.owner_name, salt)
    starts, expires = _aware(exc.starts_at), _aware(exc.expires_at)
    state = "expired" if expires <= at else ("scheduled" if starts > at else "active")
    return {
        "exceptionId": str(exc.id),
        "ledgerSeq": _seq(index, str(exc.id), f"The exception on {control.ref}"),
        "controlRef": control.ref,
        "justification": justification,
        "justificationRedacted": j_redacted,
        "ownerName": owner,
        "ownerNameRedacted": o_redacted,
        "startsAt": _iso(starts),
        "expiresAt": _iso(expires),
        "createdAt": _iso(exc.created_at),
        "stateAtEnd": state,
    }


# ------------------------------------------------------------------ package


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def file_name(content: WritContent) -> str:
    domain = _slug(content.tenant.primary_domain)
    p = content.period
    return f"writ-{domain}-{content.framework.key}-{p.start}-to-{p.end}.zip"


_README = """\
{product} writ (evidence pack)

Tenant:    {tenant}
Framework: {framework}
Period:    {start} to {end} (UTC, inclusive)
Key ID:    {key_id}

Open summary.html in a browser for the report. It makes no network requests.

To verify this writ offline (Python 3.10+ and the cryptography package):

    python verify.py {name} --key-id {key_id}

Ask the tenant owner for the key ID (`adj ledger key`) rather than trusting
the one printed above, and prefer your own copy of verify.py
(apps/api/adjudicator/writ_verify.py in the {product} repository) over the
one in this zip. Any change to any file makes verification fail and names
the file.

Or open verify.html (from this zip, or the copy on the project site) in a
current browser and choose this zip. It runs the same checks on your machine
and sends nothing anywhere.

oscal/ holds the same evidence as OSCAL 1.2.3 Assessment Results and, when
anything is open, a POA&M, for GRC tools that read OSCAL. They are covered
by the signed manifest like every other file.

The ledger entries in this writ carry Merkle inclusion proofs (RFC 9162) to
the signed checkpoint in ledger/checkpoint.json. Entries for other tenants
are not in the writ at all.
{timestamp}{raw}"""

_TIMESTAMP_NOTE = """
The checkpoint is timestamped by {tsa} (RFC 3161, {gen_time}). To check
the token with OpenSSL, using that TSA's root certificate (root.pem):

    openssl ts -verify -token_in -in ledger/timestamp.tst \\
        -digest {digest} -CAfile root.pem
"""

_RAW_WARNING = """
WARNING: this writ includes raw tool output in raw/. Those files are NOT
redacted and contain user names, object IDs and IP addresses.
"""


def package(
    content: WritContent, *, data_dir: Path, summary_html: str
) -> tuple[bytes, dict[str, Any]]:
    """Sign a manifest over every file and return ``(zip bytes, manifest)``."""
    if content.checkpoint_entry is None:
        raise WritRefused("A writ needs a checkpoint. Export it with export_writ.")
    name = file_name(content)
    files: dict[str, bytes] = {
        "summary.html": summary_html.encode("utf-8"),
        "controls.json": _json_bytes(
            [
                {
                    "ref": c.ref,
                    "title": c.title,
                    "family": c.family,
                    "statusAtStart": c.start.as_json(),
                    "statusAtEnd": c.end.as_json(),
                    "mappedChecks": c.checks,
                    "resultCount": c.result_count,
                    "documents": c.documents,
                    "ruling": c.ruling,
                    "exceptionIds": c.exception_ids,
                    "coverage": (
                        {
                            "days": c.coverage.days,
                            "counts": dict(c.coverage.counts),
                            "summary": c.coverage.line,
                        }
                        if c.coverage
                        else None
                    ),
                    "dailyStatus": [{"day": d.day.isoformat(), "status": d.status} for d in c.days],
                }
                for c in content.controls
            ]
        ),
        "runs.json": _json_bytes(content.runs),
        "documents.json": _json_bytes(content.documents),
        "rulings.json": _json_bytes(content.rulings),
        "exceptions.json": _json_bytes(content.exceptions),
        "ledger/entries.jsonl": b"".join(canonical_bytes(e) + b"\n" for e in content.entries),
        "ledger/checkpoint.json": _json_bytes(
            {
                "checkpoint": content.checkpoint_entry,
                "timestamp": content.timestamp_entry,
                "timestampToken": writ_verify.TIMESTAMP_FILE if content.timestamp_token else None,
            }
        ),
        "ledger/public-key.pem": content.public_pem.encode("ascii"),
        "verify.py": Path(writ_verify.__file__).read_bytes(),
        "verify.html": VERIFY_HTML.read_bytes(),
        "README.txt": _README.format(
            product=PRODUCT_NAME,
            tenant=f"{content.tenant.display_name} ({content.tenant.primary_domain})",
            framework=content.framework.name,
            start=content.period.start,
            end=content.period.end,
            key_id=content.key_id,
            name=name,
            raw=_RAW_WARNING if content.include_raw else "",
            timestamp=(
                _TIMESTAMP_NOTE.format(
                    tsa=content.timestamp_entry["payload"].get("tsa"),
                    gen_time=content.timestamp_entry["payload"].get("genTime"),
                    digest=content.checkpoint_entry["entryHash"],
                )
                if content.timestamp_entry
                else ""
            ),
        ).encode("utf-8"),
    }
    if content.timestamp_token:
        files[writ_verify.TIMESTAMP_FILE] = content.timestamp_token
    files[oscal_export.AR_PATH] = _json_bytes(oscal_export.assessment_results(content))
    if content.workloads is not None:
        files["identity/workloads.json"] = _json_bytes(content.workloads)
    if content.tier0 is not None:
        files["identity/tier0.json"] = _json_bytes(content.tier0)
    if content.sod is not None:
        files["identity/sod.json"] = _json_bytes(content.sod)
    if content.conditional_access is not None:
        files["configuration/conditional-access.json"] = _json_bytes(content.conditional_access)
    if content.posture is not None:
        files["configuration/authentication-and-secure-score.json"] = _json_bytes(content.posture)
    if content.policy is not None:
        files["configuration/policy-repository.json"] = _json_bytes(content.policy)
    if content.policy_documents is not None:
        files["documents/policy-documents.json"] = _json_bytes(content.policy_documents)
    if content.request_lists:
        from adjudicator.request_lists import answered_table
        from adjudicator.review_sheets import write_table_csv

        index = []
        used_names: set[str] = set()
        for view in content.request_lists:
            path = f"requests/{_folder(_slug(view.title), used_names)}.csv"
            files[path] = write_table_csv(answered_table(view))
            index.append(
                {
                    "listId": view.id,
                    "title": view.title,
                    "sourceFile": view.source_file,
                    "sourceSha256": view.source_sha256,
                    "statusAt": _iso(view.at),
                    "counts": view.counts,
                    "path": path,
                }
            )
        files["requests.json"] = _json_bytes(index)
    plan = oscal_export.poam(content)
    if plan is not None:
        files[oscal_export.POAM_PATH] = _json_bytes(plan)
    files.update({path: _json_bytes(rows) for path, rows in content.results.items()})
    files.update(content.files)

    unsigned: dict[str, Any] = {
        "format": FORMAT,
        "product": {"name": PRODUCT_NAME, "version": __version__},
        "generatedAt": _iso(content.generated_at),
        "generatedBy": content.generated_by,
        "tenant": {
            "id": str(content.tenant.id),
            "displayName": content.tenant.display_name,
            "primaryDomain": content.tenant.primary_domain,
        },
        "framework": {
            "key": content.framework.key,
            "name": content.framework.name,
            "version": content.framework.version,
        },
        "period": {
            "from": content.period.start.isoformat(),
            "to": content.period.end.isoformat(),
            "statusAt": _iso(content.status_at),
        },
        "redacted": True,
        "includesRaw": content.include_raw,
        "ledger": {
            "checkpointSeq": content.checkpoint_entry["seq"],
            "checkpointHash": content.checkpoint_entry["entryHash"],
            "treeSize": content.tree_size,
            "rootHash": content.root_hash,
            "entries": len(content.entries),
            "omittedEntries": content.omitted_count,
            "timestamped": content.timestamp_token is not None,
        },
        "publicKey": {"pem": content.public_pem, "keyId": content.key_id},
        "files": [
            {"path": path, "sha256": sha256_bytes(data), "bytes": len(data)}
            for path, data in sorted(files.items())
        ],
    }
    key = load_or_create(data_dir, ledger_has_entries=True)
    if key.key_id != content.key_id:
        raise WritRefused("The signing key changed while the writ was being built. Try again.")
    manifest = {**unsigned, "signature": key.sign_hex(canonical_bytes(unsigned))}

    buffer = io.BytesIO()
    stamp = _aware(content.generated_at).astimezone(UTC).timetuple()[:6]
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in [("manifest.json", _json_bytes(manifest)), *sorted(files.items())]:
            info = zipfile.ZipInfo(path, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buffer.getvalue(), manifest


def _timestamp_if_configured(session: Session, head: Checkpoint, actor: str) -> Checkpoint:
    """With ADJ_TSA_URL set, timestamp the writ's checkpoint. A TSA that's down or answers
    badly doesn't stop the export: the writ goes out without a timestamp."""
    from adjudicator import timestamping
    from adjudicator.config import get_settings

    if not get_settings().tsa_url:
        return head
    try:
        timestamping.timestamp_with_settings(session, actor=actor, checkpoint_seq=head.seq)
    except Exception as error:  # noqa: BLE001 - any TSA failure leaves the writ untimestamped
        session.rollback()
        logger.warning("Writ exported without a timestamp: %s", error)
    return head


@dataclass(frozen=True)
class ExportedWrit:
    file_name: str
    data: bytes
    manifest: dict[str, Any]
    ledger_seq: int


def export_writ(
    session: Session,
    *,
    data_dir: Path,
    tenant: Tenant,
    framework: Framework,
    period: Period,
    include_raw: bool,
    actor: str,
    now: datetime | None = None,
) -> ExportedWrit:
    """Build, sign and ledger a writ. Commits the ``writ.exported`` entry."""
    from adjudicator.writ_summary import render_summary

    try:
        verified = verify_database(session, data_dir, check_artifacts=False)
        if verified.ok and verified.head_seq:
            # Only checkpoint a ledger that verifies; collect refuses the rest.
            head = checkpoints.create(session, data_dir=data_dir, actor=actor)
            head = _timestamp_if_configured(session, head, actor)
        else:
            head = None
    except checkpoints.CheckpointProblem as error:
        raise WritRefused(str(error)) from None
    content = collect(
        session,
        data_dir=data_dir,
        tenant=tenant,
        framework=framework,
        period=period,
        include_raw=include_raw,
        actor=actor,
        now=now,
        checkpoint=head,
    )
    data, manifest = package(content, data_dir=data_dir, summary_html=render_summary(content))
    manifest_bytes = _json_bytes(manifest)
    entry = append(
        session,
        entry_type="writ.exported",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "writId": str(uuid.uuid4()),
            "framework": framework.key,
            "periodFrom": period.start.isoformat(),
            "periodTo": period.end.isoformat(),
            "headSeq": content.head_seq,
            "checkpointSeq": content.checkpoint_entry["seq"] if content.checkpoint_entry else None,
            "manifestSha256": sha256_bytes(manifest_bytes),
            "zipSha256": sha256_bytes(data),
            "fileCount": len(manifest["files"]) + 1,
            "includesRaw": include_raw,
        },
    )
    session.commit()
    return ExportedWrit(file_name(content), data, manifest, entry.seq)
