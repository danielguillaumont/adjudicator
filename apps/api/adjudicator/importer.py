"""Import a tool's output file into a tenant. No FastAPI imports.

Flow: size check -> parse (refuses files that aren't the claimed tool) ->
resolve the tenant -> idempotency check by SHA-256 -> store the raw artifact
-> upsert checks -> write the run and redacted results.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from adjudicator import ledger
from adjudicator.artifacts import sha256_hex, store_artifact
from adjudicator.models import Check, CheckResult, CollectionRun, Tenant
from adjudicator.parsers import LABELS, ParsedRun, ToolName, parse_runs_for_tool
from adjudicator.parsers.common import MAX_UPLOAD_BYTES, ParseError
from adjudicator.redaction import redact, redact_value, scrub_title

UNKNOWN_DOMAIN = "unknown.invalid"
DEFAULT_ACTOR = "owner"


class ImportRefused(ValueError):
    """The file is valid but can't go into this tenant. The message is safe to show."""


@dataclass(frozen=True)
class ImportOutcome:
    run: CollectionRun
    created: bool
    tenant_created: bool
    message: str


def _describe(run: CollectionRun, tool: ToolName) -> str:
    when = run.executed_at.strftime("%Y-%m-%d %H:%M UTC")
    return f"{LABELS[tool]} run from {when}"


def resolve_tenant(
    session: Session, parsed: ParsedRun, tenant_id: uuid.UUID | None, *, demo: bool = False
) -> tuple[Tenant, bool]:
    """The tenant this run belongs to, creating one from the file when none exists."""
    if tenant_id is not None:
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise ImportRefused(
                "That tenant doesn't exist. Pick a tenant from the list and try again."
            )
        if parsed.tenant_guid and tenant.tenant_guid and parsed.tenant_guid != tenant.tenant_guid:
            raise ImportRefused(
                f"This file is from Microsoft tenant {parsed.tenant_guid} "
                f"({parsed.tenant_name or 'unnamed'}), but {tenant.display_name} is "
                f"{tenant.tenant_guid}. Choose the matching tenant or leave it on 'Detect'."
            )
        if parsed.tenant_guid and not tenant.tenant_guid:
            clash = session.scalar(select(Tenant).where(Tenant.tenant_guid == parsed.tenant_guid))
            if clash is not None:
                raise ImportRefused(
                    f"This file belongs to {clash.display_name}, which already exists."
                )
            tenant.tenant_guid = parsed.tenant_guid
        return tenant, False
    if parsed.tenant_guid:
        tenant = session.scalar(select(Tenant).where(Tenant.tenant_guid == parsed.tenant_guid))
        if tenant is not None:
            return tenant, False
    else:
        tenants = session.scalars(select(Tenant).limit(2)).all()
        if len(tenants) == 1:
            return tenants[0], False
        if tenants:
            raise ImportRefused(
                "This file doesn't name its tenant. Choose the tenant it belongs to."
            )
    tenant = Tenant(
        display_name=parsed.tenant_name or "Imported tenant",
        tenant_guid=parsed.tenant_guid,
        primary_domain=parsed.tenant_domain or UNKNOWN_DOMAIN,
        is_demo=demo,
    )
    session.add(tenant)
    session.flush()
    return tenant, True


def record_tenant_created(session: Session, tenant: Tenant, *, actor: str, data_dir: Path) -> None:
    ledger.append(
        session,
        entry_type="tenant.created",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "tenantId": str(tenant.id),
            "displayName": tenant.display_name,
            "tenantGuid": tenant.tenant_guid,
            "primaryDomain": tenant.primary_domain,
            "isDemo": tenant.is_demo,
        },
    )


def _upsert_checks(session: Session, parsed: ParsedRun) -> None:
    refs = [r.check_ref for r in parsed.results]
    known = {
        c.check_ref: c for c in session.scalars(select(Check).where(Check.check_ref.in_(refs)))
    }
    for result in parsed.results:
        check = known.get(result.check_ref)
        if check is None:
            session.add(
                Check(
                    check_ref=result.check_ref,
                    tool=parsed.tool,
                    title=scrub_title(result.title),
                    help_url=result.help_url,
                )
            )
        else:
            check.title = scrub_title(result.title)
            check.help_url = result.help_url or check.help_url


def _import_parsed(
    session: Session,
    *,
    tool: ToolName,
    parsed: ParsedRun,
    data: bytes,
    digest: str,
    data_dir: Path,
    tenant_id: uuid.UUID | None,
    demo: bool,
    actor: str,
    note: str = "",
) -> ImportOutcome:
    """Store one parsed run of ``data``. Commits on success."""
    tenant, tenant_created = resolve_tenant(session, parsed, tenant_id, demo=demo)
    if tenant_created:
        record_tenant_created(session, tenant, actor=actor, data_dir=data_dir)

    existing = session.scalar(
        select(CollectionRun).where(
            CollectionRun.tenant_id == tenant.id, CollectionRun.artifact_sha256 == digest
        )
    )
    if existing is not None:
        session.rollback()
        return ImportOutcome(
            run=existing,
            created=False,
            tenant_created=False,
            message=f"Already imported: this file is the {_describe(existing, tool)}. "
            "Nothing changed.",
        )

    store_artifact(session, data_dir, data, "application/json")
    _upsert_checks(session, parsed)
    run = CollectionRun(
        tenant_id=tenant.id,
        tool=parsed.tool,
        tool_version=parsed.tool_version,
        executed_at=parsed.executed_at,
        artifact_sha256=digest,
        parser_version=parsed.parser_version,
    )
    session.add(run)
    session.flush()
    salt = tenant.redaction_salt
    session.add_all(
        CheckResult(
            run_id=run.id,
            check_ref=r.check_ref,
            outcome=r.outcome,
            severity=r.severity,
            details_redacted=redact(r.details, salt),
            original_outcome=r.original_outcome,
            override=r.override,
            override_note_redacted=redact(r.override_note, salt) if r.override_note else None,
            attributes=redact_value(r.attributes, salt),
        )
        for r in parsed.results
    )
    counts: dict[str, int] = {}
    for r in parsed.results:
        counts[r.outcome] = counts.get(r.outcome, 0) + 1
    ledger.append(
        session,
        entry_type="run.imported",
        tenant_id=tenant.id,
        actor=actor,
        data_dir=data_dir,
        payload={
            "runId": str(run.id),
            "tool": run.tool,
            "toolVersion": run.tool_version,
            "parserVersion": run.parser_version,
            "executedAt": run.executed_at.isoformat(),
            "artifactSha256": digest,
            "resultCount": len(parsed.results),
            "outcomeCounts": dict(sorted(counts.items())),
        },
    )
    if parsed.tool == "tcm":
        from adjudicator import tcm_store

        tcm_store.record_collection(
            session,
            tenant=tenant,
            run=run,
            document=json.loads(data.decode("utf-8-sig")),
            data_dir=data_dir,
            actor=actor,
        )
    try:
        session.commit()
    except IntegrityError:
        # A concurrent import of the same file won the race.
        session.rollback()
        winner = session.scalar(
            select(CollectionRun).where(
                CollectionRun.tenant_id == tenant.id, CollectionRun.artifact_sha256 == digest
            )
        )
        if winner is None:
            raise
        return ImportOutcome(winner, False, False, f"Already imported: {_describe(winner, tool)}.")
    return ImportOutcome(
        run=run,
        created=True,
        tenant_created=tenant_created,
        message=f"Imported the {_describe(run, tool)} with {len(parsed.results)} results "
        f"into {tenant.display_name}.{note}",
    )


def import_runs(
    session: Session,
    *,
    tool: ToolName,
    data: bytes,
    data_dir: Path,
    tenant_id: uuid.UUID | None = None,
    demo: bool = False,
    actor: str = DEFAULT_ACTOR,
) -> list[ImportOutcome]:
    """Import every run in one file: one per tenant for a multi-tenant Maester report.

    With ``tenant_id`` (an upload into a chosen tenant, or an ingest token), only that
    tenant's run is imported from a multi-tenant report; the other tenants are skipped.
    The file is stored once; importing it again is a no-op for each tenant.
    """
    if len(data) > MAX_UPLOAD_BYTES:
        raise ParseError(f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    runs = parse_runs_for_tool(tool, data)
    digest = sha256_hex(data)
    note = ""
    if len(runs) > 1 and tenant_id is not None:
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise ImportRefused(
                "That tenant doesn't exist. Pick a tenant from the list and try again."
            )
        mine = [r for r in runs if tenant.tenant_guid and r.tenant_guid == tenant.tenant_guid]
        if not mine:
            raise ImportRefused(
                f"This multi-tenant report has {len(runs)} tenants, and none is "
                f"{tenant.display_name}. Upload it without choosing a tenant to import them all."
            )
        skipped = len(runs) - 1
        note = f" {skipped} other tenant{'s' if skipped != 1 else ''} in the report were skipped."
        runs = (mine[0],)
    return [
        _import_parsed(
            session,
            tool=tool,
            parsed=parsed,
            data=data,
            digest=digest,
            data_dir=data_dir,
            tenant_id=tenant_id,
            demo=demo,
            actor=actor,
            note=note,
        )
        for parsed in runs
    ]


def import_run(
    session: Session,
    *,
    tool: ToolName,
    data: bytes,
    data_dir: Path,
    tenant_id: uuid.UUID | None = None,
    demo: bool = False,
    actor: str = DEFAULT_ACTOR,
) -> ImportOutcome:
    """Import a file holding one run (or one tenant's run, with ``tenant_id``)."""
    outcomes = import_runs(
        session,
        tool=tool,
        data=data,
        data_dir=data_dir,
        tenant_id=tenant_id,
        demo=demo,
        actor=actor,
    )
    if len(outcomes) != 1:
        raise ImportRefused(
            f"This file holds runs for {len(outcomes)} tenants; import it with import_runs."
        )
    return outcomes[0]


FILE_PATTERNS: dict[ToolName, str] = {
    "scubagear": "ScubaResults*.json",
    "maester": "TestResults-*.json",
    "prowler": "*.ocsf.json",
    "tcm": "tcm-*.json",
    "checks": "checks-*.json",
}


def collect_files(tool: ToolName, path: Path) -> list[Path]:
    """``path`` itself when it's a file, else every matching file below it, sorted."""
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(p for p in path.rglob(FILE_PATTERNS[tool]) if p.is_file())
    raise FileNotFoundError(f"{path} doesn't exist.")
