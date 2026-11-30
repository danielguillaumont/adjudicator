"""Model tests: constraints, defaults and the UTC datetime type on SQLite."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from adjudicator import models as m
from adjudicator import schemas

T0 = datetime(2026, 9, 1, 6, tzinfo=UTC)
SHA = "a" * 64


def _tenant() -> m.Tenant:
    return m.Tenant(
        display_name="Harbourline Dental Group (fictional)", primary_domain="harbourline.example"
    )


def _run(session: Session, tenant: m.Tenant, sha: str = SHA) -> m.CollectionRun:
    if session.get(m.Artifact, sha) is None:
        session.add(
            m.Artifact(sha256=sha, media_type="application/json", size=10, storage_path="x")
        )
    run = m.CollectionRun(
        tenant=tenant,
        tool="maester",
        tool_version="2.1.0",
        executed_at=T0,
        artifact_sha256=sha,
        parser_version="maester-1",
    )
    session.add(run)
    return run


def test_tenant_defaults_and_salt_is_never_serialised(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        session.add(tenant)
        session.commit()
        assert len(tenant.redaction_salt) == 64
        assert tenant.is_demo is False
        dumped = schemas.TenantRead.model_validate(tenant).model_dump(by_alias=True)
        assert "redactionSalt" not in dumped and "redaction_salt" not in dumped
        assert dumped["displayName"].endswith("(fictional)")


def test_two_tenants_get_different_salts(engine: Engine) -> None:
    with Session(engine) as session:
        a, b = _tenant(), _tenant()
        session.add_all([a, b])
        session.commit()
        assert a.redaction_salt != b.redaction_salt


def test_datetimes_round_trip_as_aware_utc(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        _run(session, tenant)
        session.commit()
        session.expire_all()
        run = session.scalars(select(m.CollectionRun)).one()
        assert run.executed_at == T0 and run.executed_at.tzinfo is not None


def test_offset_datetimes_are_normalised_to_utc(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        run = _run(session, tenant)
        run.executed_at = datetime(2026, 9, 1, 8, tzinfo=timezone(timedelta(hours=2)))
        session.commit()
        session.expire_all()
        assert session.scalars(select(m.CollectionRun)).one().executed_at == T0


def test_naive_datetimes_are_refused(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        run = _run(session, tenant)
        run.executed_at = datetime(2026, 9, 1, 6)
        with pytest.raises(StatementError, match="Naive datetimes"):
            session.commit()


def test_same_artifact_cannot_create_two_runs_for_one_tenant(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        _run(session, tenant)
        session.commit()
        _run(session, tenant)
        with pytest.raises(IntegrityError):
            session.commit()


def test_outcome_enum_is_enforced_by_the_database(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        run = _run(session, tenant)
        session.add(m.Check(check_ref="maester:MT.1001", tool="maester", title="t", help_url=None))
        session.add(m.CheckResult(run=run, check_ref="maester:MT.1001", outcome="maybe"))
        with pytest.raises((IntegrityError, StatementError, LookupError)):
            session.commit()


def test_result_keeps_original_and_override(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        run = _run(session, tenant)
        session.add(
            m.Check(check_ref="scuba:MS.AAD.1.1v1", tool="scubagear", title="t", help_url=None)
        )
        session.add(
            m.CheckResult(
                run=run,
                check_ref="scuba:MS.AAD.1.1v1",
                outcome="skipped",
                original_outcome="fail",
                override="omitted",
                override_note_redacted="Accepted risk",
                attributes={"criticality": "Shall"},
            )
        )
        session.commit()
        result = session.scalars(select(m.CheckResult)).one()
        read = schemas.CheckResultRead.model_validate(result)
        assert (read.outcome, read.original_outcome, read.override) == (
            "skipped",
            "fail",
            "omitted",
        )


def test_deleting_a_run_cascades_to_its_results(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        run = _run(session, tenant)
        session.add(m.Check(check_ref="maester:MT.1001", tool="maester", title="t", help_url=None))
        session.add(m.CheckResult(run=run, check_ref="maester:MT.1001", outcome="pass"))
        session.commit()
        session.delete(run)
        session.commit()
        assert session.scalars(select(m.CheckResult)).all() == []


def test_control_and_mapping_uniqueness(engine: Engine) -> None:
    with Session(engine) as session:
        framework = m.Framework(
            key="nist-csf-2",
            name="NIST CSF",
            version="2.0",
            licence="Public domain",
            text_included=True,
        )
        control = m.Control(framework=framework, ref="PR.AA-01", title="Identities are managed")
        session.add_all(
            [
                framework,
                control,
                m.Check(check_ref="maester:MT.1001", tool="maester", title="t", help_url=None),
            ]
        )
        session.commit()
        assert control.freshness_days == m.DEFAULT_CONTROL_FRESHNESS_DAYS
        session.add(
            m.Mapping(
                check_ref="maester:MT.1001",
                control_id=control.id,
                origin="curated",
                status="approved",
            )
        )
        session.commit()
        session.add(
            m.Mapping(
                check_ref="maester:MT.1001", control_id=control.id, origin="owner", status="pending"
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_ruling_and_exception_defaults(engine: Engine) -> None:
    with Session(engine) as session:
        tenant = _tenant()
        framework = m.Framework(key="k", name="n", version="1", licence="l", text_included=False)
        control = m.Control(framework=framework, ref="X-1", title="t")
        session.add_all([tenant, framework, control])
        session.flush()
        ruling = m.Ruling(
            control_id=control.id,
            tenant_id=tenant.id,
            decision="effective",
            note="Checked",
            author="IT lead",
            evidence_fingerprint=SHA,
        )
        exception = m.ControlException(
            control_id=control.id,
            tenant_id=tenant.id,
            justification="Break-glass group",
            owner_name="IT lead",
            expires_at=T0 + timedelta(days=30),
        )
        session.add_all([ruling, exception])
        session.commit()
        assert ruling.freshness_days == m.DEFAULT_RULING_FRESHNESS_DAYS
        assert schemas.ExceptionRead.model_validate(exception).expires_at == T0 + timedelta(days=30)


def test_ledger_seq_and_hashes_are_unique(engine: Engine) -> None:
    def entry(seq: int, prev: str, digest: str) -> m.LedgerEntry:
        return m.LedgerEntry(
            seq=seq,
            entry_type="test",
            actor="system",
            payload={},
            payload_sha256=SHA,
            prev_hash=prev,
            entry_hash=digest,
            signature="s" * 128,
        )

    with Session(engine) as session:
        session.add(entry(1, "0" * 64, "1" * 64))
        session.commit()
        session.add(entry(2, "0" * 64, "2" * 64))  # forks the chain: same prev_hash
        with pytest.raises(IntegrityError):
            session.commit()


@pytest.mark.parametrize(
    "payload",
    [
        {"displayName": " ", "primaryDomain": "harbourline.example"},
        {"displayName": "x", "primaryDomain": "not a domain"},
        {"displayName": "x", "primaryDomain": "harbourline.example", "tenantGuid": "nope"},
        {"displayName": "x", "primaryDomain": "harbourline.example", "extra": 1},
    ],
)
def test_tenant_create_validation(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        schemas.TenantCreate.model_validate(payload)
