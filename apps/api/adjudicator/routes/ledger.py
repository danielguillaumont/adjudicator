"""The evidence ledger: a filterable list and full verification. Read-only."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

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
from adjudicator.schemas import LedgerPage, LedgerRow, LedgerVerifyResult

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
