"""Ledger checkpoints: signed Merkle tree heads over the ledger (v3 M1, ADR 0023).

A checkpoint is an ordinary ledger entry (``ledger.checkpoint``) whose payload holds the
tree size and the RFC 9162 root of the first ``treeSize`` entries, so it is itself
hash-chained and signed. With it, one entry can be proved without the rest of the ledger
(an inclusion proof), and a later checkpoint can be proved to extend an earlier one (a
consistency proof).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from adjudicator import ledger, merkle
from adjudicator.models import LedgerEntry

CHECKPOINT: Final = "ledger.checkpoint"
TIMESTAMPED: Final = "ledger.timestamped"
ALGORITHM: Final = "RFC 9162 SHA-256"


class CheckpointProblem(ValueError):
    pass


@dataclass(frozen=True)
class Checkpoint:
    seq: int
    tree_size: int
    root_hash: str
    created_at: Any
    created: bool = False


def _view(entry: LedgerEntry, *, created: bool = False) -> Checkpoint:
    return Checkpoint(
        seq=entry.seq,
        tree_size=int(entry.payload["treeSize"]),
        root_hash=str(entry.payload["rootHash"]),
        created_at=entry.created_at,
        created=created,
    )


def leaves(session: Session, size: int) -> list[bytes]:
    """Leaf hashes of entries 1..size, in order."""
    hashes = session.scalars(
        select(LedgerEntry.entry_hash).where(LedgerEntry.seq <= size).order_by(LedgerEntry.seq)
    ).all()
    if len(hashes) != size:
        raise CheckpointProblem(f"The ledger has fewer than {size} entries.")
    return [merkle.leaf_hash(h) for h in hashes]


def create(session: Session, *, data_dir: Path, actor: str) -> Checkpoint:
    """Checkpoint every entry so far. If nothing was added since the last checkpoint,
    that checkpoint is returned instead of adding another. Commits."""
    size = session.scalar(select(func.count()).select_from(LedgerEntry)) or 0
    if size == 0:
        raise CheckpointProblem("The ledger is empty: there is nothing to checkpoint yet.")
    # Nothing new since the last checkpoint (timestamps of it don't count as new).
    for last in session.scalars(select(LedgerEntry).order_by(LedgerEntry.seq.desc()).limit(10)):
        if last.entry_type == TIMESTAMPED:
            continue
        if last.entry_type == CHECKPOINT and last.payload["treeSize"] == last.seq - 1:
            return _view(last)
        break
    root = merkle.root(leaves(session, size)).hex()
    entry = ledger.append(
        session,
        entry_type=CHECKPOINT,
        payload={"treeSize": size, "rootHash": root, "algorithm": ALGORITHM},
        actor=actor,
        data_dir=data_dir,
    )
    session.commit()
    return _view(entry, created=True)


def all_checkpoints(session: Session) -> list[Checkpoint]:
    rows = session.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == CHECKPOINT).order_by(LedgerEntry.seq)
    )
    return [_view(r) for r in rows]


def _checkpoint(session: Session, seq: int | None, *, covering: int = 0) -> Checkpoint:
    if seq is not None:
        entry = session.get(LedgerEntry, seq)
        if entry is None or entry.entry_type != CHECKPOINT:
            raise CheckpointProblem(f"Entry {seq} isn't a checkpoint.")
        return _view(entry)
    found = [c for c in all_checkpoints(session) if c.tree_size >= covering]
    if not found:
        raise CheckpointProblem(
            f"No checkpoint covers entry {covering} yet. Create one with `adj ledger checkpoint`."
        )
    return found[-1]


def inclusion(session: Session, seq: int, checkpoint_seq: int | None = None) -> dict[str, Any]:
    """Prove entry ``seq`` is in a checkpoint (the latest that covers it, by default)."""
    entry = session.get(LedgerEntry, seq)
    if entry is None:
        raise CheckpointProblem(f"There is no ledger entry {seq}.")
    head = _checkpoint(session, checkpoint_seq, covering=seq)
    if seq > head.tree_size:
        raise CheckpointProblem(
            f"Checkpoint {head.seq} covers entries 1 to {head.tree_size}, not entry {seq}."
        )
    tree = leaves(session, head.tree_size)
    path = merkle.inclusion_proof(seq - 1, tree)
    return {
        "seq": seq,
        "entryHash": entry.entry_hash,
        "leafIndex": seq - 1,
        "checkpointSeq": head.seq,
        "treeSize": head.tree_size,
        "rootHash": head.root_hash,
        "algorithm": ALGORITHM,
        "path": [p.hex() for p in path],
    }


def consistency(session: Session, first_seq: int, second_seq: int) -> dict[str, Any]:
    """Prove checkpoint ``second_seq`` extends checkpoint ``first_seq`` unchanged."""
    first = _checkpoint(session, first_seq)
    second = _checkpoint(session, second_seq)
    if not first.tree_size < second.tree_size:
        raise CheckpointProblem("The second checkpoint must cover more entries than the first.")
    path = merkle.consistency_proof(first.tree_size, leaves(session, second.tree_size))
    return {
        "first": {"seq": first.seq, "treeSize": first.tree_size, "rootHash": first.root_hash},
        "second": {"seq": second.seq, "treeSize": second.tree_size, "rootHash": second.root_hash},
        "algorithm": ALGORITHM,
        "path": [p.hex() for p in path],
    }


def verify_inclusion_document(proof: dict[str, Any]) -> bool:
    """Check an inclusion proof document on its own (no database). Pure."""
    try:
        return merkle.verify_inclusion(
            int(proof["leafIndex"]),
            int(proof["treeSize"]),
            merkle.leaf_hash(str(proof["entryHash"])),
            [bytes.fromhex(p) for p in proof["path"]],
            bytes.fromhex(str(proof["rootHash"])),
        )
    except (KeyError, TypeError, ValueError):
        return False
