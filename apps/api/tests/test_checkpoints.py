"""Ledger checkpoints and proofs (v3 M1, ADR 0023)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import checkpoints, cli, demo, keys, ledger, merkle
from adjudicator.importer import import_run
from adjudicator.ledger import EntryView, verify_database, verify_entries
from adjudicator.models import LedgerEntry

ROOT = Path(__file__).resolve().parents[3]
STORY_DIR = ROOT / "fixtures" / "harbourline"


def _import(session: Session, data_dir: Path, first: int, last: int) -> None:
    story = json.loads((STORY_DIR / "story.json").read_text(encoding="utf-8"))
    for entry in story["files"][first:last]:
        data = (STORY_DIR / entry["path"]).read_bytes()
        import_run(session, tool=entry["tool"], data=data, data_dir=data_dir)


@pytest.fixture
def session(engine: Engine, data_dir: Path) -> Session:
    with Session(engine) as s:
        _import(s, data_dir, 0, 6)
        yield s  # type: ignore[misc]


def test_checkpoints_cover_the_ledger_and_verify(session: Session, data_dir: Path) -> None:
    first = checkpoints.create(session, data_dir=data_dir, actor="tests")
    size = first.tree_size
    assert first.created and first.seq == size + 1
    entries = session.scalars(select(LedgerEntry).order_by(LedgerEntry.seq)).all()
    expected = merkle.root([merkle.leaf_hash(e.entry_hash) for e in entries[:size]]).hex()
    assert first.root_hash == expected
    # Nothing new: the same checkpoint, no extra entry.
    again = checkpoints.create(session, data_dir=data_dir, actor="tests")
    assert (again.seq, again.created) == (first.seq, False)
    _import(session, data_dir, 6, 9)
    second = checkpoints.create(session, data_dir=data_dir, actor="tests")
    assert second.created and second.tree_size > first.tree_size
    report = verify_database(session, data_dir)
    assert report.ok, report.message
    assert "2 checkpoints match their Merkle roots" in report.message


def test_every_entry_has_an_inclusion_proof(session: Session, data_dir: Path) -> None:
    head = checkpoints.create(session, data_dir=data_dir, actor="tests")
    for seq in range(1, head.tree_size + 1):
        proof = checkpoints.inclusion(session, seq)
        assert proof["checkpointSeq"] == head.seq and proof["rootHash"] == head.root_hash
        assert checkpoints.verify_inclusion_document(proof)
        forged = {**proof, "entryHash": "ab" * 32}
        assert not checkpoints.verify_inclusion_document(forged)
    # The checkpoint itself isn't in its own tree.
    with pytest.raises(checkpoints.CheckpointProblem, match="No checkpoint covers entry"):
        checkpoints.inclusion(session, head.seq)
    assert not checkpoints.verify_inclusion_document({"leafIndex": "x"})


def test_later_checkpoints_extend_earlier_ones(session: Session, data_dir: Path) -> None:
    first = checkpoints.create(session, data_dir=data_dir, actor="tests")
    _import(session, data_dir, 6, 8)
    second = checkpoints.create(session, data_dir=data_dir, actor="tests")
    proof = checkpoints.consistency(session, first.seq, second.seq)
    assert merkle.verify_consistency(
        first.tree_size,
        second.tree_size,
        bytes.fromhex(first.root_hash),
        bytes.fromhex(second.root_hash),
        [bytes.fromhex(p) for p in proof["path"]],
    )
    with pytest.raises(checkpoints.CheckpointProblem, match="more entries"):
        checkpoints.consistency(session, second.seq, first.seq)
    with pytest.raises(checkpoints.CheckpointProblem, match="isn't a checkpoint"):
        checkpoints.consistency(session, 1, second.seq)


def test_a_forged_checkpoint_fails_even_with_a_valid_signature(
    session: Session, data_dir: Path
) -> None:
    """An operator holding the key re-signs a checkpoint over a different history."""
    checkpoints.create(session, data_dir=data_dir, actor="tests")
    copy = [EntryView.of(r) for r in session.scalars(select(LedgerEntry).order_by(LedgerEntry.seq))]
    key = keys.load_or_create(data_dir, ledger_has_entries=True)
    last = copy[-1]
    payload = {**last.payload, "rootHash": "00" * 32}
    from adjudicator.provenance import fingerprint

    body = ledger.entry_body(
        seq=last.seq,
        tenant_id=last.tenant_id,
        entry_type=last.entry_type,
        actor=last.actor,
        created_at=last.created_at,
        payload_sha256=fingerprint(payload),
    )
    entry_hash = ledger.compute_entry_hash(last.prev_hash, body)
    copy[-1] = dataclasses.replace(
        last,
        payload=payload,
        payload_sha256=fingerprint(payload),
        entry_hash=entry_hash,
        signature=key.sign_hex(entry_hash.encode("ascii")),
    )
    public = ledger.stored_public_key(data_dir)
    assert public is not None
    report = verify_entries(copy, public)
    assert not report.ok and report.broken_seq == last.seq
    assert "Merkle root doesn't match" in report.message


def test_api_checkpoints_and_proofs(engine: Engine, data_dir: Path, client: TestClient) -> None:
    with Session(engine) as s:
        _import(s, data_dir, 0, 4)
    assert client.get("/api/ledger/checkpoints").json()["checkpoints"] == []
    assert client.get("/api/ledger/entries/2/proof").status_code == 404
    made = client.post("/api/ledger/checkpoints").json()
    assert made["created"] and made["treeSize"] >= 4
    listed = client.get("/api/ledger/checkpoints").json()
    assert listed["algorithm"] == "RFC 9162 SHA-256" and len(listed["checkpoints"]) == 1
    proof = client.get("/api/ledger/entries/2/proof").json()
    assert checkpoints.verify_inclusion_document(proof)
    with Session(engine) as s:
        _import(s, data_dir, 4, 6)
    later = client.post("/api/ledger/checkpoints").json()
    consistency = client.get(
        "/api/ledger/checkpoints/consistency", params={"from": made["seq"], "to": later["seq"]}
    )
    assert consistency.status_code == 200 and consistency.json()["path"]
    entry_types = client.get("/api/ledger?limit=5").json()["entryTypes"]
    assert entry_types["ledger.checkpoint"] == "Checkpoint (Merkle tree head)"


def test_cli_checkpoint_and_proof(
    engine: Engine, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["ledger", "checkpoint"]) == 1  # empty ledger
    assert "nothing to checkpoint" in capsys.readouterr().err
    with Session(engine) as s:
        demo.seed(s, data_dir, STORY_DIR)
    assert cli.main(["ledger", "checkpoint"]) == 0
    assert capsys.readouterr().out.startswith("Checkpoint ")
    assert cli.main(["ledger", "checkpoint"]) == 0
    assert "Nothing new since checkpoint" in capsys.readouterr().out
    assert cli.main(["ledger", "proof", "3"]) == 0
    proof = json.loads(capsys.readouterr().out)
    assert proof["seq"] == 3 and checkpoints.verify_inclusion_document(proof)
