"""Writs (evidence packs): a signed zip of one framework's evidence for a period.

``collect`` gathers everything for one tenant, framework and period. Check
details are already redacted. Owner-written text (ruling notes, exception
justifications and owner names) is redacted here. ``render_summary``
(in ``writ_summary``) turns it into a self-contained HTML report.
``package`` signs a manifest and zips it all. ``export_writ`` does the three
and records a ``writ.exported`` ledger entry.

Layout (format ``adjudicator-writ/1``, verified by ``writ_verify``):

    manifest.json              signed: files + sha256, ledger head, public key
    summary.html               self-contained report, no external requests
    controls.json              every control: status at start and end, reasons
    controls/<ref>/results.json  redacted results of mapped checks in the period
    controls/<ref>/evidence/*  attached manual evidence (PDF/PNG)
    runs.json, documents.json, rulings.json, exceptions.json   ledger-backed indexes
    ledger/entries.jsonl       the chain from entry 1; other tenants sealed
    ledger/public-key.pem
    raw/*.json                 only with include_raw (unredacted tool output)
    verify.py, README.txt

See docs/adr/0010-writ-format.md.
"""

from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import __version__, writ_verify
from adjudicator.artifacts import read_blob
from adjudicator.branding import PRODUCT_NAME
from adjudicator.dockets import ControlDocket, check_titles, framework_dockets
from adjudicator.drift import cadence, day_coverage, drift_events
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
from adjudicator.provenance import canonical_bytes, sha256_bytes
from adjudicator.redaction import redact
from adjudicator.status import STATUS_LABELS

FORMAT: Final = writ_verify.FORMAT
MAX_PERIOD_DAYS: Final = 400
_EXTENSIONS: Final = {"application/pdf": "pdf", "image/png": "png"}
_SAFE: Final = re.compile(r"[^A-Za-z0-9._-]+")


class WritRefused(ValueError):
    """The writ can't be built. The message is safe to show and says what to do."""


# ------------------------------------------------------------------ period


@dataclass(frozen=True)
class Period:
    """Whole UTC days, ``start`` to ``end`` inclusive."""

    start: date
    end: date

    @property
    def start_at(self) -> datetime:
        return datetime.combine(self.start, time.min, tzinfo=UTC)

    @property
    def end_at(self) -> datetime:
        """Exclusive: midnight after the last day."""
        return datetime.combine(self.end + timedelta(days=1), time.min, tzinfo=UTC)

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def parse_period(start: str | date, end: str | date, *, today: date) -> Period:
    def as_date(value: str | date, what: str) -> date:
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise WritRefused(
                f"The {what} date must look like 2026-09-01, not {value!r}."
            ) from None

    period = Period(as_date(start, "start"), as_date(end, "end"))
    if period.start > period.end:
        raise WritRefused("The period starts after it ends. Swap the dates.")
    if period.end > today:
        raise WritRefused(
            f"The period ends in the future ({period.end}). End it on or before {today}."
        )
    if period.days > MAX_PERIOD_DAYS:
        raise WritRefused(
            f"The period is {period.days} days; a writ covers at most {MAX_PERIOD_DAYS}. "
            "Export one per audit period."
        )
    return period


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
    controls: list[ControlView]
    results: dict[str, list[dict[str, Any]]]
    runs: list[dict[str, Any]]
    documents: list[dict[str, Any]]
    rulings: list[dict[str, Any]]
    exceptions: list[dict[str, Any]]
    coverage: list[ToolCoverage]
    drift: list[DriftView]
    files: dict[str, bytes] = field(default_factory=dict)  # evidence and raw files

    @property
    def sealed_count(self) -> int:
        return sum(1 for e in self.entries if e.get("sealed"))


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


def _entry_json(entry: EntryView, tenant: Tenant) -> dict[str, Any]:
    if entry.tenant_id not in (None, str(tenant.id)):
        return {
            "seq": entry.seq,
            "sealed": True,
            "prevHash": entry.prev_hash,
            "entryHash": entry.entry_hash,
            "signature": entry.signature,
        }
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
) -> WritContent:
    """Gather everything a writ contains. Reads only; records nothing."""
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
    for tool in ("maester", "scubagear"):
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

    entries = [
        _entry_json(entry, tenant)
        for entry in iter_entries(session)
        if entry.seq <= report.head_seq
    ]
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
        entries=entries,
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
{raw}"""

_RAW_WARNING = """
WARNING: this writ includes raw tool output in raw/. Those files are NOT
redacted and contain user names, object IDs and IP addresses.
"""


def package(
    content: WritContent, *, data_dir: Path, summary_html: str
) -> tuple[bytes, dict[str, Any]]:
    """Sign a manifest over every file and return ``(zip bytes, manifest)``."""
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
                }
                for c in content.controls
            ]
        ),
        "runs.json": _json_bytes(content.runs),
        "documents.json": _json_bytes(content.documents),
        "rulings.json": _json_bytes(content.rulings),
        "exceptions.json": _json_bytes(content.exceptions),
        "ledger/entries.jsonl": b"".join(canonical_bytes(e) + b"\n" for e in content.entries),
        "ledger/public-key.pem": content.public_pem.encode("ascii"),
        "verify.py": Path(writ_verify.__file__).read_bytes(),
        "README.txt": _README.format(
            product=PRODUCT_NAME,
            tenant=f"{content.tenant.display_name} ({content.tenant.primary_domain})",
            framework=content.framework.name,
            start=content.period.start,
            end=content.period.end,
            key_id=content.key_id,
            name=name,
            raw=_RAW_WARNING if content.include_raw else "",
        ).encode("utf-8"),
    }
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
            "headSeq": content.head_seq,
            "headHash": content.head_hash,
            "entries": len(content.entries),
            "sealedEntries": content.sealed_count,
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

    content = collect(
        session,
        data_dir=data_dir,
        tenant=tenant,
        framework=framework,
        period=period,
        include_raw=include_raw,
        actor=actor,
        now=now,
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
            "manifestSha256": sha256_bytes(manifest_bytes),
            "zipSha256": sha256_bytes(data),
            "fileCount": len(manifest["files"]) + 1,
            "includesRaw": include_raw,
        },
    )
    session.commit()
    return ExportedWrit(file_name(content), data, manifest, entry.seq)
