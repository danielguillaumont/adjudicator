"""Identity snapshots (Excommunicado, access reviews): list, detail, grants, diff.

Read-only. Every response is redacted: users appear as UPN tokens and objects
as ``id-`` tokens; raw names, UPNs and object IDs never leave the API.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from adjudicator.database import get_session
from adjudicator.dockets import DocketProblem, NotFound, resolve_tenant
from adjudicator.identity_store import (
    get_snapshot,
    list_snapshots,
    snapshot_detail,
    snapshot_diff,
    snapshot_grants,
    snapshot_summary,
)
from adjudicator.models import IdentitySnapshot, Tenant
from adjudicator.schemas import (
    SnapshotDetail,
    SnapshotDiff,
    SnapshotGrants,
    SnapshotList,
    SnapshotSummary,
    SodMatchRead,
    SodReport,
    SodRuleRead,
    TenantRead,
    Tier0Path,
    Tier0Report,
    WorkloadCounts,
    WorkloadList,
    WorkloadRead,
)

router = APIRouter(prefix="/api/identity", tags=["Identity"])
SessionDep = Annotated[Session, Depends(get_session)]
PrincipalKindName = Literal["member", "guest", "service_principal", "group"]


def _snapshot(session: Session, snapshot_id: uuid.UUID) -> tuple[IdentitySnapshot, Tenant]:
    snapshot = get_snapshot(session, snapshot_id)
    if snapshot is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That snapshot doesn't exist. Pick one from the list."
        )
    tenant = session.get(Tenant, snapshot.tenant_id)
    if tenant is None:  # pragma: no cover - guarded by the foreign key
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That snapshot's tenant doesn't exist.")
    return snapshot, tenant


def _tenant_problem(error: DocketProblem) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if isinstance(error, NotFound)
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(code, str(error))


@router.get("/snapshots", response_model=SnapshotList)
def snapshots(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> SnapshotList:
    """Identity snapshots for the tenant, newest first."""
    try:
        tenant = resolve_tenant(session, tenant_id)
    except NotFound:
        return SnapshotList(tenant=None, snapshots=[])
    except DocketProblem as error:
        raise _tenant_problem(error) from None
    return SnapshotList(
        tenant=TenantRead.model_validate(tenant),
        snapshots=[
            SnapshotSummary.model_validate(snapshot_summary(s))
            for s in list_snapshots(session, tenant.id)
        ],
    )


@router.get("/snapshots/{snapshot_id}", response_model=SnapshotDetail)
def snapshot(session: SessionDep, snapshot_id: uuid.UUID) -> SnapshotDetail:
    """One snapshot: counts, gaps, privileged role holders, apps and guest domains."""
    found, tenant = _snapshot(session, snapshot_id)
    return SnapshotDetail.model_validate(snapshot_detail(session, found, tenant.redaction_salt))


@router.get("/snapshots/{snapshot_id}/workloads", response_model=WorkloadList)
def workloads(session: SessionDep, snapshot_id: uuid.UUID) -> WorkloadList:
    """Every service principal with a named risk level and the findings that set it."""
    from adjudicator.workload_store import as_json, assess_snapshot

    found, tenant = _snapshot(session, snapshot_id)
    assessments = assess_snapshot(session, found, tenant.redaction_salt)
    counts = dict.fromkeys(("critical", "high", "medium", "low", "none"), 0)
    for item in assessments:
        counts[item.level] += 1
    return WorkloadList(
        snapshot_id=str(found.id),
        taken_at=found.taken_at,
        counts=WorkloadCounts(**counts),
        workloads=[WorkloadRead.model_validate(as_json(a)) for a in assessments],
    )


@router.get("/snapshots/{snapshot_id}/tier0", response_model=Tier0Report)
def tier0(
    session: SessionDep,
    snapshot_id: uuid.UUID,
    output: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
) -> Tier0Report | Response:
    """Everyone who holds, or can obtain, a tier-0 role, with the shortest route."""
    from adjudicator.review_sheets import write_table_csv
    from adjudicator.tier0_store import as_json, snapshot_paths

    found, tenant = _snapshot(session, snapshot_id)
    paths = snapshot_paths(session, found, tenant.redaction_salt)
    if output == "csv":
        table = [["Principal", "Kind", "Route", "Steps"]]
        table += [[p.node.label, p.node.kind, p.sentence(), str(len(p.steps))] for p in paths]
        name = f"adjudicator-tier0-{found.taken_at.strftime('%Y%m%d')}.csv"
        return Response(
            write_table_csv(table),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    return Tier0Report(
        snapshot_id=str(found.id),
        taken_at=found.taken_at,
        holders=len(paths),
        direct=sum(1 for p in paths if p.direct),
        paths=[Tier0Path.model_validate(as_json(p)) for p in paths],
    )


@router.get("/snapshots/{snapshot_id}/sod", response_model=SodReport)
def separation_of_duties(session: SessionDep, snapshot_id: uuid.UUID) -> SodReport:
    """Separation-of-duties rules and who matches them in this snapshot."""
    from adjudicator.config import get_settings
    from adjudicator.sod import RuleProblem
    from adjudicator.sod_store import match_json, rule_json, rules_for, snapshot_matches

    found, tenant = _snapshot(session, snapshot_id)
    try:
        rules = rules_for(get_settings())
    except RuleProblem as problem:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"A separation-of-duties rule can't be used: {problem}",
        ) from problem
    matches = snapshot_matches(session, found, tenant.redaction_salt, rules)
    return SodReport(
        snapshot_id=str(found.id),
        taken_at=found.taken_at,
        rules=[SodRuleRead.model_validate(rule_json(r)) for r in rules],
        matches=[SodMatchRead.model_validate(match_json(m)) for m in matches],
    )


@router.get("/snapshots/{snapshot_id}/grants", response_model=SnapshotGrants)
def grants(
    session: SessionDep,
    snapshot_id: uuid.UUID,
    privileged: bool = False,
    kind: PrincipalKindName | None = None,
) -> SnapshotGrants:
    """Every grant in a snapshot, optionally only privileged ones or one principal kind."""
    found, tenant = _snapshot(session, snapshot_id)
    return SnapshotGrants.model_validate(
        {
            "snapshot": snapshot_summary(found),
            "grants": snapshot_grants(
                session,
                found,
                tenant.redaction_salt,
                privileged_only=privileged,
                principal_kind=kind,
            ),
        }
    )


@router.get("/diff", response_model=SnapshotDiff)
def diff(
    session: SessionDep,
    from_id: Annotated[uuid.UUID | None, Query(alias="from")] = None,
    to_id: Annotated[uuid.UUID | None, Query(alias="to")] = None,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
) -> SnapshotDiff:
    """Grants added and removed between two snapshots (default: the newest two)."""
    if from_id is None or to_id is None:
        try:
            tenant = resolve_tenant(session, tenant_id)
        except DocketProblem as error:
            raise _tenant_problem(error) from None
        newest = list_snapshots(session, tenant.id)
        if len(newest) < 2:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "A comparison needs two snapshots. Take another snapshot first.",
            )
        to_id = to_id or newest[0].id
        from_id = from_id or next(s.id for s in newest if s.id != to_id)
    before, tenant = _snapshot(session, from_id)
    after, other = _snapshot(session, to_id)
    if tenant.id != other.id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Those snapshots are from different tenants. Compare snapshots of one tenant.",
        )
    if before.taken_at > after.taken_at:
        before, after = after, before
    return SnapshotDiff.model_validate(snapshot_diff(session, before, after, tenant.redaction_salt))
