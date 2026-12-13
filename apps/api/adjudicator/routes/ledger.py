"""The evidence ledger: a filterable list, full verification, checkpoints and proofs.

The only write is a checkpoint, which appends a signed Merkle tree head (ADR 0023)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import checkpoints, timestamping
from adjudicator import timestamps as ts
from adjudicator.config import get_settings
from adjudicator.database import get_session
from adjudicator.keys import public_key_id
from adjudicator.ledger import (
    ENTRY_TYPES,
    EntryView,
    entry_problem,
    stored_public_key,
    verify_database,
)
from adjudicator.models import LedgerEntry, Tenant
from adjudicator.schemas import (
    CheckpointList,
    CheckpointRead,
    ConsistencyProof,
    InclusionProof,
    LedgerPage,
    LedgerRow,
    LedgerVerifyResult,
    TimestampRead,
)
from adjudicator.security import CLIENT_HEADER, actor_for

router = APIRouter(prefix="/api/ledger", tags=["Ledger"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("", response_model=LedgerPage)
def list_entries(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID | None, Query(alias="tenantId")] = None,
    entry_type: Annotated[str | None, Query(alias="entryType", max_length=60)] = None,
    before_seq: Annotated[int | None, Query(alias="beforeSeq", ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> LedgerPage:
    query = select(LedgerEntry)
    if tenant_id is not None:
        query = query.where(LedgerEntry.tenant_id == tenant_id)
    if entry_type:
        query = query.where(LedgerEntry.entry_type == entry_type)
    if before_seq is not None:
        query = query.where(LedgerEntry.seq < before_seq)
    rows = list(session.scalars(query.order_by(LedgerEntry.seq.desc()).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]

    key = stored_public_key(get_settings().data_dir)
    previous = dict(
        session.execute(
            select(LedgerEntry.seq, LedgerEntry.entry_hash).where(
                LedgerEntry.seq.in_([row.seq - 1 for row in rows])
            )
        ).all()
    )
    names = dict(session.execute(select(Tenant.id, Tenant.display_name)).all())

    entries = []
    for row in rows:
        view = EntryView.of(row)
        problem = "No signing key found in data/keys." if key is None else entry_problem(view, key)
        if problem is None and row.seq > 1:
            expected = previous.get(row.seq - 1)
            if expected is None:
                problem = f"Entry {row.seq - 1} is missing."
            elif expected != row.prev_hash:
                problem = f"Entry {row.seq}: its link to entry {row.seq - 1} is broken."
        entries.append(
            LedgerRow(
                seq=row.seq,
                tenant_id=row.tenant_id,
                tenant_name=names.get(row.tenant_id) if row.tenant_id else None,
                entry_type=row.entry_type,
                entry_label=ENTRY_TYPES.get(row.entry_type, row.entry_type),
                actor=row.actor,
                payload=row.payload,
                payload_sha256=row.payload_sha256,
                prev_hash=row.prev_hash,
                entry_hash=row.entry_hash,
                created_at=row.created_at,
                verified=problem is None,
                problem=problem,
            )
        )
    return LedgerPage(
        entries=entries,
        next_before_seq=rows[-1].seq if more and rows else None,
        entry_types=dict(ENTRY_TYPES),
    )


@router.get("/verify", response_model=LedgerVerifyResult)
def verify(session: SessionDep) -> LedgerVerifyResult:
    data_dir = get_settings().data_dir
    report = verify_database(session, data_dir)
    key = stored_public_key(data_dir)
    return LedgerVerifyResult(
        ok=report.ok,
        checked=report.checked,
        artifacts_checked=report.artifacts_checked,
        head_seq=report.head_seq,
        head_hash=report.head_hash,
        broken_seq=report.broken_seq,
        message=report.message,
        public_key_id=public_key_id(key) if key else None,
    )


ClientDep = Annotated[str, Header(alias=CLIENT_HEADER)]


def _problem(error: checkpoints.CheckpointProblem) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, str(error))


def _read(c: checkpoints.Checkpoint) -> CheckpointRead:
    return CheckpointRead(
        seq=c.seq,
        tree_size=c.tree_size,
        root_hash=c.root_hash,
        created_at=c.created_at,
        created=c.created,
    )


@router.get("/checkpoints", response_model=CheckpointList)
def list_checkpoints(session: SessionDep) -> CheckpointList:
    """Signed Merkle tree heads over the ledger, oldest first, with their RFC 3161
    timestamps re-verified offline."""
    settings = get_settings()
    roots = timestamping.configured_roots(settings.data_dir, settings.tsa_roots)
    records = {r.seq: r for r in timestamping.all_timestamps(session)}
    checks = timestamping.verify_all(session, settings.data_dir, roots) if records else []
    return CheckpointList(
        algorithm=checkpoints.ALGORITHM,
        checkpoints=[_read(c) for c in checkpoints.all_checkpoints(session)],
        timestamps=[
            TimestampRead(
                seq=check.seq,
                checkpoint_seq=records[check.seq].checkpoint_seq,
                tsa=records[check.seq].tsa,
                gen_time=records[check.seq].gen_time,
                verified=check.ok,
                message=check.message,
            )
            for check in checks
        ],
        timestamps_enabled=bool(settings.tsa_url),
    )


@router.post("/timestamps", response_model=TimestampRead)
def create_timestamp(session: SessionDep, client: ClientDep) -> TimestampRead:
    """Timestamp the latest checkpoint with the configured TSA (opt-in; only a hash is sent)."""
    try:
        record = timestamping.timestamp_with_settings(session, actor=actor_for(client))
    except timestamping.TimestampingOff as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    except (ts.TimestampError, checkpoints.CheckpointProblem) as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from None
    return TimestampRead(
        seq=record.seq,
        checkpoint_seq=record.checkpoint_seq,
        tsa=record.tsa,
        gen_time=record.gen_time,
        verified=True,
        message="Verified when stored.",
    )


@router.post("/checkpoints", response_model=CheckpointRead)
def create_checkpoint(session: SessionDep, client: ClientDep) -> CheckpointRead:
    """Checkpoint every entry so far (returns the last one if nothing is new)."""
    try:
        made = checkpoints.create(
            session, data_dir=get_settings().data_dir, actor=actor_for(client)
        )
    except checkpoints.CheckpointProblem as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    return _read(made)


@router.get("/checkpoints/consistency", response_model=ConsistencyProof)
def consistency_proof(
    session: SessionDep,
    first: Annotated[int, Query(alias="from", ge=1)],
    second: Annotated[int, Query(alias="to", ge=1)],
) -> ConsistencyProof:
    """Prove checkpoint ``to`` extends checkpoint ``from`` without changing it."""
    try:
        return ConsistencyProof.model_validate(checkpoints.consistency(session, first, second))
    except checkpoints.CheckpointProblem as error:
        raise _problem(error) from None


@router.get("/entries/{seq}/proof", response_model=InclusionProof)
def inclusion_proof(
    seq: int,
    session: SessionDep,
    checkpoint: Annotated[int | None, Query(ge=1)] = None,
) -> InclusionProof:
    """Prove one entry is in a checkpoint, without the rest of the ledger."""
    try:
        return InclusionProof.model_validate(checkpoints.inclusion(session, seq, checkpoint))
    except checkpoints.CheckpointProblem as error:
        raise _problem(error) from None
