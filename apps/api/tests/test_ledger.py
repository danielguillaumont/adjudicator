"""Evidence ledger: chain, signatures, append-only guards, tamper detection (Phase 3).

Tamper tests only ever modify detached copies (lists of EntryView, or a copied
database file). The real ledger is never changed.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import os
import shutil
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, select, text, update
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from adjudicator import cli, database, demo, keys, ledger
from adjudicator.importer import import_run
from adjudicator.ledger import GENESIS_HASH, EntryView, LedgerImmutable, verify_entries
from adjudicator.models import (
    LEDGER_TRIGGERS_POSTGRESQL,
    LEDGER_TRIGGERS_SQLITE,
    Artifact,
    LedgerEntry,
)
from adjudicator.provenance import fingerprint

ROOT = Path(__file__).resolve().parents[3]
STORY_DIR = ROOT / "fixtures" / "harbourline"
MAESTER_21 = ROOT / "fixtures" / "contract" / "maester" / "v2.1" / "TestResults-contract.json"


@pytest.fixture
def seeded(engine: Engine, data_dir: Path) -> list[EntryView]:
    with Session(engine) as session:
        demo.seed(session, data_dir, STORY_DIR)
        return [
            EntryView.of(row)
            for row in session.scalars(select(LedgerEntry).order_by(LedgerEntry.seq))
        ]


def _public(data_dir: Path) -> Ed25519PublicKey:
    key = ledger.stored_public_key(data_dir)
    assert key is not None
    return key


def _seed_small(session: Session, data_dir: Path, runs: int = 6) -> None:
    """Import the first few story files: a short real chain for tests that change things."""
    story = json.loads((STORY_DIR / "story.json").read_text(encoding="utf-8"))
    for entry in story["files"][:runs]:
        data = (STORY_DIR / entry["path"]).read_bytes()
        import_run(session, tool=entry["tool"], data=data, data_dir=data_dir)


@pytest.fixture
def small(engine: Engine, data_dir: Path) -> None:
    with Session(engine) as session:
        _seed_small(session, data_dir)


@pytest.fixture(scope="module")
def chain(tmp_path_factory: pytest.TempPathFactory) -> tuple[list[EntryView], Ed25519PublicKey]:
    """The seeded story's ledger as detached copies, built once for the tamper tests."""
    data_dir = tmp_path_factory.mktemp("chain") / "data"
    engine = create_engine("sqlite+pysqlite:///:memory:")
    database.Base.metadata.create_all(engine)
    with Session(engine) as session:
        demo.seed(session, data_dir, STORY_DIR)
        entries = [
            EntryView.of(r) for r in session.scalars(select(LedgerEntry).order_by(LedgerEntry.seq))
        ]
    engine.dispose()
    key = ledger.stored_public_key(data_dir)
    assert key is not None
    return entries, key


def _resign(entry: EntryView, prev_hash: str | None = None) -> EntryView:
    """Recompute the hash of a tampered copy (without the real key)."""
    prev = entry.prev_hash if prev_hash is None else prev_hash
    body = ledger.entry_body(
        seq=entry.seq,
        tenant_id=entry.tenant_id,
        entry_type=entry.entry_type,
        actor=entry.actor,
        created_at=entry.created_at,
        payload_sha256=entry.payload_sha256,
    )
    return dataclasses.replace(
        entry, prev_hash=prev, entry_hash=ledger.compute_entry_hash(prev, body)
    )


# --------------------------------------------------------------------- chain


def test_imports_append_a_linked_signed_chain(seeded: list[EntryView], data_dir: Path) -> None:
    assert [e.seq for e in seeded] == list(range(1, 99))
    assert seeded[0].entry_type == "tenant.created" and seeded[0].prev_hash == GENESIS_HASH
    assert {e.entry_type for e in seeded[1:]} == {"run.imported"}
    assert all(b.prev_hash == a.entry_hash for a, b in itertools.pairwise(seeded))
    assert {e.actor for e in seeded} == {"demo seed"}
    run_payload = seeded[1].payload
    assert set(run_payload) == {
        "runId",
        "tool",
        "toolVersion",
        "parserVersion",
        "executedAt",
        "artifactSha256",
        "resultCount",
        "outcomeCounts",
    }
    report = verify_entries(seeded, _public(data_dir))
    assert report.ok and report.checked == 98 and report.head_seq == 98


def test_duplicate_import_appends_nothing(engine: Engine, data_dir: Path) -> None:
    with Session(engine) as session:
        import_run(session, tool="maester", data=MAESTER_21.read_bytes(), data_dir=data_dir)
        import_run(session, tool="maester", data=MAESTER_21.read_bytes(), data_dir=data_dir)
        types = list(session.scalars(select(LedgerEntry.entry_type).order_by(LedgerEntry.seq)))
    assert types == ["tenant.created", "run.imported"]


def test_verify_database_checks_artifacts(
    seeded: list[EntryView], engine: Engine, data_dir: Path
) -> None:
    with Session(engine) as session:
        report = ledger.verify_database(session, data_dir)
        assert report.ok and report.artifacts_checked == 97
        assert report.message.startswith("Ledger verified: 98 entries")
        artifact = session.scalars(select(Artifact).order_by(Artifact.sha256)).first()
        assert artifact is not None
        path = data_dir / artifact.storage_path
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        changed = ledger.verify_database(session, data_dir)
        assert not changed.ok and "was changed on disk" in changed.message
        path.unlink()
        missing = ledger.verify_database(session, data_dir)
        assert "missing from the artifact store" in missing.message
        path.write_bytes(original)
        assert ledger.verify_database(session, data_dir).ok


# ------------------------------------------------------------ tamper (copies)


def test_tampered_payload_is_detected(chain: tuple[list[EntryView], Ed25519PublicKey]) -> None:
    seeded, key = chain
    copy = list(seeded)
    copy[9] = dataclasses.replace(copy[9], payload={**copy[9].payload, "resultCount": 1})
    report = verify_entries(copy, key)
    assert not report.ok and report.broken_seq == 10
    assert report.message == "Entry 10: the payload was changed after it was recorded."
    assert report.checked == 9


def test_tampered_hash_is_detected(chain: tuple[list[EntryView], Ed25519PublicKey]) -> None:
    seeded, key = chain
    copy = list(seeded)
    copy[19] = dataclasses.replace(copy[19], entry_hash="f" * 64)
    report = verify_entries(copy, key)
    assert report.message == "Entry 20: the entry hash doesn't match its contents."


def test_consistent_rewrite_without_the_key_fails_the_signature(
    chain: tuple[list[EntryView], Ed25519PublicKey],
) -> None:
    seeded, key = chain
    copy = list(seeded)
    payload = {**copy[29].payload, "resultCount": 1}
    copy[29] = _resign(
        dataclasses.replace(copy[29], payload=payload, payload_sha256=fingerprint(payload))
    )
    report = verify_entries(copy, key)
    assert report.message == "Entry 30: the signature is invalid (not made by this ledger's key)."


def test_tampered_signature_is_detected(chain: tuple[list[EntryView], Ed25519PublicKey]) -> None:
    seeded, key = chain
    copy = list(seeded)
    signature = copy[39].signature
    flipped = ("0" if signature[0] != "0" else "1") + signature[1:]
    copy[39] = dataclasses.replace(copy[39], signature=flipped)
    report = verify_entries(copy, key)
    assert report.broken_seq == 40 and "signature is invalid" in report.message


def test_deleted_row_is_detected(chain: tuple[list[EntryView], Ed25519PublicKey]) -> None:
    seeded, key = chain
    copy = seeded[:49] + seeded[50:]
    report = verify_entries(copy, key)
    assert report.message == "Entry 50 is missing: the sequence jumps from 49 to 51."
    several = seeded[:9] + seeded[12:]
    assert "Entries 10 to 12 are missing" in verify_entries(several, key).message


def test_reordered_rows_are_detected(chain: tuple[list[EntryView], Ed25519PublicKey]) -> None:
    seeded, key = chain
    # Rows swapped in place (sequence numbers exchanged).
    copy = list(seeded)
    copy[59], copy[60] = (
        dataclasses.replace(seeded[60], seq=60),
        dataclasses.replace(seeded[59], seq=61),
    )
    report = verify_entries(copy, key)
    assert (
        report.message
        == "Entry 60: its link to entry 59 is broken (the previous hash doesn't match)."
    )
    # Rows delivered out of order.
    shuffled = [*seeded[:70], seeded[71], seeded[70], *seeded[72:]]
    assert "Entry 71 is missing" in verify_entries(shuffled, key).message
    backwards = [*seeded[:5], seeded[3]]
    assert verify_entries(backwards, key).message == (
        "Entry 4 is out of order: it appears after entry 5."
    )


def test_a_different_key_fails_every_signature(
    chain: tuple[list[EntryView], Ed25519PublicKey],
) -> None:
    seeded, _ = chain
    report = verify_entries(seeded, Ed25519PrivateKey.generate().public_key())
    assert report.broken_seq == 1 and "signature is invalid" in report.message


def test_cli_verify_on_a_tampered_database_copy(
    tmp_path: Path, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    original = tmp_path / "ledger.sqlite3"
    engine = create_engine(f"sqlite+pysqlite:///{original.as_posix()}")
    database._enable_sqlite_foreign_keys(engine)
    database.Base.metadata.create_all(engine)
    database.configure(engine)
    with Session(engine) as session:
        _seed_small(session, data_dir)
    assert cli.main(["ledger", "verify"]) == 0
    assert "Ledger verified: 7 entries" in capsys.readouterr().out
    engine.dispose()

    copy = tmp_path / "ledger-copy.sqlite3"
    shutil.copyfile(original, copy)
    with sqlite3.connect(copy) as conn:  # tamper with the COPY only
        conn.execute("DROP TRIGGER ledger_entries_no_update")
        conn.execute("UPDATE ledger_entries SET actor = 'someone else' WHERE seq = 5")
    copy_engine = create_engine(f"sqlite+pysqlite:///{copy.as_posix()}")
    database.configure(copy_engine)
    assert cli.main(["ledger", "verify"]) == 1
    err = capsys.readouterr().err
    assert "Ledger verification FAILED. Entry 5: the entry hash doesn't match its contents." in err
    assert "Entries before the break that verified: 4." in err
    copy_engine.dispose()


# -------------------------------------------------------------- append-only


def test_orm_refuses_updates_and_deletes(small: None, engine: Engine) -> None:
    with Session(engine) as session:
        row = session.get(LedgerEntry, 5)
        assert row is not None
        row.actor = "someone else"
        with pytest.raises(LedgerImmutable, match="can't be changed"):
            session.flush()
        session.rollback()
        session.delete(session.get(LedgerEntry, 5))
        with pytest.raises(LedgerImmutable, match="can't be deleted"):
            session.flush()
        session.rollback()
        with pytest.raises(LedgerImmutable):
            session.execute(update(LedgerEntry).where(LedgerEntry.seq == 5).values(actor="x"))
        with pytest.raises(LedgerImmutable):
            session.execute(delete(LedgerEntry).where(LedgerEntry.seq == 5))


def test_sqlite_triggers_refuse_raw_sql(small: None, engine: Engine) -> None:
    with engine.connect() as conn:
        for statement in (
            "UPDATE ledger_entries SET actor = 'x' WHERE seq = 5",
            "DELETE FROM ledger_entries WHERE seq = 5",
        ):
            with pytest.raises(DatabaseError, match="append-only"):
                conn.execute(text(statement))
            conn.rollback()
        assert conn.execute(text("SELECT count(*) FROM ledger_entries")).scalar_one() == 7


def test_migration_freezes_the_same_trigger_sql() -> None:
    import importlib.util

    path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "0002_ledger_append_only.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0002", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SQLITE == LEDGER_TRIGGERS_SQLITE
    assert module.POSTGRESQL == LEDGER_TRIGGERS_POSTGRESQL


# ---------------------------------------------------------------------- key


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes only (Windows has no 0600)")
def test_key_file_is_owner_only(small: None, data_dir: Path) -> None:
    private, _ = keys.key_paths(data_dir)
    assert private.stat().st_mode & 0o777 == 0o600
    assert private.parent.stat().st_mode & 0o777 == 0o700


def test_key_is_generated_once_and_never_printed(
    engine: Engine,
    data_dir: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    assert cli.main(["import", "scubagear", str(STORY_DIR / "scubagear" / "2026-09-05")]) == 0
    assert cli.main(["ledger", "verify"]) == 0
    private, public = keys.key_paths(data_dir)
    pem = private.read_text(encoding="ascii")
    assert "PRIVATE KEY" in pem and "PRIVATE KEY" not in public.read_text(encoding="ascii")
    out = capsys.readouterr()
    body = pem.splitlines()[1]
    for text_seen in (out.out, out.err, caplog.text):
        assert "PRIVATE KEY" not in text_seen and body not in text_seen
    key = keys.load_or_create(data_dir, ledger_has_entries=True)
    assert body not in repr(key) and key.key_id in repr(key)


def test_missing_key_with_entries_is_refused(small: None, engine: Engine, data_dir: Path) -> None:
    shutil.rmtree(data_dir / "keys")
    keys._CACHE.clear()
    with Session(engine) as session:
        with pytest.raises(keys.SigningKeyMissing, match="Restore data/keys"):
            import_run(session, tool="maester", data=MAESTER_21.read_bytes(), data_dir=data_dir)
        session.rollback()
        report = ledger.verify_database(session, data_dir)
    assert not report.ok and "no signing key" in report.message


# --------------------------------------------------------------------- perf


def test_verify_10k_entries_under_5_seconds(engine: Engine, data_dir: Path) -> None:
    key = keys.load_or_create(data_dir, ledger_has_entries=False)
    start = datetime(2026, 9, 1, tzinfo=UTC)
    prev = GENESIS_HASH
    rows = []
    for seq in range(1, 10_001):
        payload = {"runId": f"run-{seq}", "resultCount": seq}
        created = start + timedelta(seconds=seq)
        body = ledger.entry_body(
            seq=seq,
            tenant_id=None,
            entry_type="run.imported",
            actor="perf",
            created_at=created,
            payload_sha256=fingerprint(payload),
        )
        entry_hash = ledger.compute_entry_hash(prev, body)
        rows.append(
            LedgerEntry(
                seq=seq,
                tenant_id=None,
                entry_type="run.imported",
                actor="perf",
                payload=payload,
                payload_sha256=body["payloadSha256"],
                prev_hash=prev,
                entry_hash=entry_hash,
                signature=key.sign_hex(entry_hash.encode("ascii")),
                created_at=created,
            )
        )
        prev = entry_hash
    with Session(engine) as session:
        session.add_all(rows)
        session.commit()
        began = time.perf_counter()
        report = ledger.verify_database(session, data_dir)
        elapsed = time.perf_counter() - began
    assert report.ok and report.checked == 10_000
    assert elapsed < 5, f"verify took {elapsed:.2f}s"


# ---------------------------------------------------------------------- API


def test_ledger_api_lists_filters_pages_and_verifies(
    client: TestClient, seeded: list[EntryView]
) -> None:
    page = client.get("/api/ledger", params={"limit": 10}).json()
    assert [e["seq"] for e in page["entries"]] == list(range(98, 88, -1))
    assert all(e["verified"] and e["problem"] is None for e in page["entries"])
    assert page["nextBeforeSeq"] == 89
    assert page["entryTypes"]["run.imported"] == "Run imported"
    older = client.get("/api/ledger", params={"limit": 10, "beforeSeq": 89}).json()
    assert older["entries"][0]["seq"] == 88
    tenants = client.get("/api/ledger", params={"entryType": "tenant.created"}).json()["entries"]
    assert len(tenants) == 1 and tenants[0]["tenantName"] == "Harbourline Dental Group (fictional)"
    assert tenants[0]["entryLabel"] == "Tenant created"
    verify = client.get("/api/ledger/verify").json()
    assert verify["ok"] and verify["checked"] == 98 and len(verify["publicKeyId"]) == 16
    body = json.dumps(page)
    assert "signature" not in body.lower() or "PRIVATE" not in body


def test_api_upload_is_ledgered_with_the_client_as_actor(client: TestClient) -> None:
    client.post(
        "/api/runs",
        data={"tool": "maester"},
        files={"file": ("r.json", MAESTER_21.read_bytes(), "application/json")},
        headers={"X-Adjudicator-Client": "web"},
    )
    entries = client.get("/api/ledger").json()["entries"]
    assert [(e["entryType"], e["actor"]) for e in entries] == [
        ("run.imported", "owner via web"),
        ("tenant.created", "owner via web"),
    ]


def test_ledger_api_has_no_write_methods(client: TestClient) -> None:
    for method in ("post", "put", "delete", "patch"):
        assert getattr(client, method)("/api/ledger").status_code == 405
