"""The evidence ledger: append-only, hash-chained, Ed25519-signed.

Each entry commits to its predecessor and to its own contents:

    body       = {seq, tenantId, type, actor, createdAt, payloadSha256}
    entry_hash = sha256(prev_hash || canonical_json(body))
    signature  = Ed25519(entry_hash)

``payloadSha256`` is the SHA-256 of the canonical JSON of the payload, so the
payload, its metadata and its position are all covered. The first entry links
to 64 zeros. See docs/adr/0006-ledger-format.md.

Rows are never updated or deleted: there is no code path for it, the ORM
refuses it (``install_guards``) and database triggers refuse it (``TRIGGERS``).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy import event, func, select, text
from sqlalchemy.orm import ORMExecuteState, Session

from adjudicator.keys import load_or_create, verify_hex
from adjudicator.models import LedgerEntry
from adjudicator.provenance import canonical_bytes, fingerprint

GENESIS_HASH: Final = "0" * 64
_PG_LOCK_KEY: Final = 0x4C454447  # "LEDG": serialises appends on PostgreSQL

ENTRY_TYPES: Final = {
    "tenant.created": "Tenant created",
    "run.imported": "Run imported",
    "document.added": "Document added",
    "mapping.decided": "Mapping decided",
    "ruling.recorded": "Ruling recorded",
    "exception.created": "Exception created",
    "exception.ended": "Exception ended",
    "policy.synced": "Policy repository applied",
    "document.registered": "Policy document added",
    "document.reviewed": "Policy document reviewed",
    "catalog.synced": "Catalogs loaded",
    "catalog.imported": "Catalog imported (OSCAL)",
    "crosswalk.imported": "Crosswalk imported (OSCAL)",
    "mappings.derived": "Derived mappings updated",
    "requests.imported": "Evidence request list imported",
    "request.decided": "Evidence request answered",
    "writ.exported": "Writ exported",
    "identity.snapshot": "Identity snapshot stored",
    "ca.snapshot": "Conditional Access snapshot stored",
    "auth_methods.snapshot": "Authentication methods policy stored",
    "secure_score.recorded": "Microsoft Secure Score recorded",
    "access.settings_changed": "Access review settings changed",
    "campaign.created": "Access review started",
    "review.decided": "Access decision recorded",
    "campaign.sheet_exported": "Reviewer sheet exported",
    "campaign.sheet_imported": "Reviewer sheet imported",
    "campaign.completed": "Access review completed",
    "campaign.delegated": "Review items delegated",
    "campaign.reminded": "Reviewers reminded",
    "remediation.planned": "Revocations planned",
    "remediation.script_generated": "Revocation script generated",
    "remediation.dry_run": "Revocation dry run",
    "remediation.executed": "Revocation carried out",
    "remediation.failed": "Revocation failed",
    "remediation.verified": "Revocation verified",
    "remediation.not_observed": "Revocation not observed",
    "owner.password_set": "Owner password set",
    "ingest_token.created": "Ingest token created",
    "ingest_token.revoked": "Ingest token revoked",
    "alert_channel.created": "Alert channel added",
    "alert_channel.removed": "Alert channel removed",
    "tcm.drift_opened": "Configuration drift reported",
    "tcm.drift_resolved": "Configuration drift fixed",
    "tcm.drift_gone": "Configuration drift no longer reported",
    "tcm.baseline_changed": "TCM baseline changed",
    "ledger.checkpoint": "Checkpoint (Merkle tree head)",
    "ledger.timestamped": "Checkpoint timestamped (RFC 3161)",
}


class LedgerImmutable(RuntimeError):
    """Raised when anything tries to change or remove a ledger entry."""


# ------------------------------------------------------------------ hashing


def entry_body(
    *,
    seq: int,
    tenant_id: uuid.UUID | str | None,
    entry_type: str,
    actor: str,
    created_at: datetime,
    payload_sha256: str,
) -> dict[str, Any]:
    return {
        "seq": seq,
        "tenantId": str(tenant_id) if tenant_id is not None else None,
        "type": entry_type,
        "actor": actor,
        "createdAt": created_at.astimezone(UTC).isoformat(),
        "payloadSha256": payload_sha256,
    }


def compute_entry_hash(prev_hash: str, body: dict[str, Any]) -> str:
    return hashlib.sha256(prev_hash.encode("ascii") + canonical_bytes(body)).hexdigest()


# ------------------------------------------------------------------- append


def _last_entry(session: Session) -> LedgerEntry | None:
    return session.scalar(select(LedgerEntry).order_by(LedgerEntry.seq.desc()).limit(1))


def append(
    session: Session,
    *,
    entry_type: str,
    payload: dict[str, Any],
    actor: str,
    data_dir: Path,
    tenant_id: uuid.UUID | None = None,
) -> LedgerEntry:
    """Add an entry in the caller's transaction (flushed, not committed)."""
    if entry_type not in ENTRY_TYPES:
        raise ValueError(f"Unknown ledger entry type {entry_type!r}.")
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _PG_LOCK_KEY})
    last = _last_entry(session)
    key = load_or_create(data_dir, ledger_has_entries=last is not None)
    seq = 1 if last is None else last.seq + 1
    prev_hash = GENESIS_HASH if last is None else last.entry_hash
    created_at = datetime.now(UTC)
    payload_sha256 = fingerprint(payload)
    body = entry_body(
        seq=seq,
        tenant_id=tenant_id,
        entry_type=entry_type,
        actor=actor,
        created_at=created_at,
        payload_sha256=payload_sha256,
    )
    entry_hash = compute_entry_hash(prev_hash, body)
    entry = LedgerEntry(
        seq=seq,
        tenant_id=tenant_id,
        entry_type=entry_type,
        actor=actor[:200],
        payload=payload,
        payload_sha256=payload_sha256,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        signature=key.sign_hex(entry_hash.encode("ascii")),
        created_at=created_at,
    )
    session.add(entry)
    session.flush()
    return entry


def has_entries(session: Session) -> bool:
    return bool(session.scalar(select(func.count()).select_from(LedgerEntry)))


# ------------------------------------------------------------------- verify


@dataclass(frozen=True)
class EntryView:
    """A detached copy of a ledger row. Verification works on copies only."""

    seq: int
    tenant_id: str | None
    entry_type: str
    actor: str
    payload: dict[str, Any]
    payload_sha256: str
    prev_hash: str
    entry_hash: str
    signature: str
    created_at: datetime

    @classmethod
    def of(cls, row: LedgerEntry) -> EntryView:
        return cls(
            seq=row.seq,
            tenant_id=str(row.tenant_id) if row.tenant_id is not None else None,
            entry_type=row.entry_type,
            actor=row.actor,
            payload=dict(row.payload),
            payload_sha256=row.payload_sha256,
            prev_hash=row.prev_hash,
            entry_hash=row.entry_hash,
            signature=row.signature,
            created_at=row.created_at,
        )


@dataclass(frozen=True)
class VerifyReport:
    ok: bool
    checked: int
    artifacts_checked: int
    head_seq: int | None
    head_hash: str | None
    broken_seq: int | None = None
    message: str = ""


ArtifactCheck = Callable[[str], str | None]


def entry_problem(entry: EntryView, public_key: Ed25519PublicKey) -> str | None:
    """What is wrong with this entry on its own, or None (ignores chain links)."""
    try:
        payload_hash = fingerprint(entry.payload)
    except TypeError:
        payload_hash = ""
    if payload_hash != entry.payload_sha256:
        return f"Entry {entry.seq}: the payload was changed after it was recorded."
    body = entry_body(
        seq=entry.seq,
        tenant_id=entry.tenant_id,
        entry_type=entry.entry_type,
        actor=entry.actor,
        created_at=entry.created_at,
        payload_sha256=entry.payload_sha256,
    )
    if compute_entry_hash(entry.prev_hash, body) != entry.entry_hash:
        return f"Entry {entry.seq}: the entry hash doesn't match its contents."
    if not verify_hex(public_key, entry.signature, entry.entry_hash.encode("ascii")):
        return f"Entry {entry.seq}: the signature is invalid (not made by this ledger's key)."
    return None


def verify_entries(
    entries: Iterable[EntryView],
    public_key: Ed25519PublicKey,
    artifact_check: ArtifactCheck | None = None,
) -> VerifyReport:
    """Walk the chain from entry 1 and report the first broken link precisely."""
    from adjudicator import merkle

    expected_seq = 1
    expected_prev = GENESIS_HASH
    artifacts = 0
    head: EntryView | None = None
    # Leaf hashes so far, to check each checkpoint's Merkle root (ADR 0023).
    tree: list[bytes] = []
    checkpoints = 0

    def broken(seq: int, message: str) -> VerifyReport:
        return VerifyReport(
            ok=False,
            checked=expected_seq - 1,
            artifacts_checked=artifacts,
            head_seq=head.seq if head else None,
            head_hash=head.entry_hash if head else None,
            broken_seq=seq,
            message=message,
        )

    for entry in entries:
        if entry.seq > expected_seq:
            gap = (
                f"Entry {expected_seq} is missing"
                if entry.seq == expected_seq + 1
                else f"Entries {expected_seq} to {entry.seq - 1} are missing"
            )
            return broken(
                expected_seq, f"{gap}: the sequence jumps from {expected_seq - 1} to {entry.seq}."
            )
        if entry.seq < expected_seq:
            return broken(
                entry.seq,
                f"Entry {entry.seq} is out of order: it appears after entry {expected_seq - 1}.",
            )
        if entry.prev_hash != expected_prev:
            return broken(
                entry.seq,
                f"Entry {entry.seq}: its link to entry {entry.seq - 1} is broken "
                "(the previous hash doesn't match).",
            )
        problem = entry_problem(entry, public_key)
        if problem:
            return broken(entry.seq, problem)
        sha = entry.payload.get("artifactSha256")
        if artifact_check is not None and isinstance(sha, str):
            artifact_problem = artifact_check(sha)
            if artifact_problem:
                return broken(
                    entry.seq, f"Entry {entry.seq}: artifact {sha[:12]} {artifact_problem}."
                )
            artifacts += 1
        if entry.entry_type == "ledger.checkpoint":
            size, claimed = entry.payload.get("treeSize"), entry.payload.get("rootHash")
            if not isinstance(size, int) or not 0 < size <= len(tree):
                return broken(entry.seq, f"Entry {entry.seq}: the checkpoint's tree size is wrong.")
            if merkle.root(tree[:size]).hex() != claimed:
                return broken(
                    entry.seq,
                    f"Entry {entry.seq}: the checkpoint's Merkle root doesn't match "
                    f"entries 1 to {size}.",
                )
            checkpoints += 1
        tree.append(merkle.leaf_hash(entry.entry_hash))
        head = entry
        expected_prev = entry.entry_hash
        expected_seq += 1

    return VerifyReport(
        ok=True,
        checked=expected_seq - 1,
        artifacts_checked=artifacts,
        head_seq=head.seq if head else None,
        head_hash=head.entry_hash if head else None,
        message=f"Ledger verified: {expected_seq - 1} entries, chain intact, all signatures valid, "
        f"{artifacts} artifacts match their hashes{_checkpoint_note(checkpoints)}.",
    )


def _checkpoint_note(count: int) -> str:
    if not count:
        return ""
    if count == 1:
        return ", 1 checkpoint matches its Merkle root"
    return f", {count} checkpoints match their Merkle roots"


def file_artifact_check(data_dir: Path, storage_paths: dict[str, str]) -> ArtifactCheck:
    """Check that an artifact exists on disk and still hashes to its name."""

    def check(sha: str) -> str | None:
        rel = storage_paths.get(sha)
        if rel is None:
            return "has no artifact record"
        path = data_dir / rel
        if not path.is_file():
            return "is missing from the artifact store"
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return None if digest.hexdigest() == sha else "was changed on disk (its hash doesn't match)"

    return check


# ------------------------------------------------------------------- guards


def _refuse_changes(session: Session, _flush_context: object, _instances: object) -> None:
    for obj in session.deleted:
        if isinstance(obj, LedgerEntry):
            raise LedgerImmutable("Ledger entries can't be deleted.")
    for obj in session.dirty:
        if isinstance(obj, LedgerEntry) and session.is_modified(obj):
            raise LedgerImmutable("Ledger entries can't be changed.")


def _refuse_bulk(state: ORMExecuteState) -> None:
    if (state.is_update or state.is_delete) and any(
        mapper.class_ is LedgerEntry for mapper in state.all_mappers
    ):
        raise LedgerImmutable("Ledger entries can't be changed or deleted.")


def install_guards() -> None:
    """Refuse ORM updates and deletes of ledger rows on every session."""
    if not event.contains(Session, "before_flush", _refuse_changes):
        event.listen(Session, "before_flush", _refuse_changes)
        event.listen(Session, "do_orm_execute", _refuse_bulk)


install_guards()


def stored_public_key(data_dir: Path) -> Ed25519PublicKey | None:
    """The ledger's public key from ``data/keys``, or None when no key exists yet."""
    from adjudicator.keys import key_paths, load_public_key

    private_path, public_path = key_paths(data_dir)
    if public_path.is_file():
        return load_public_key(public_path.read_text(encoding="ascii"))
    if private_path.is_file():
        return load_or_create(data_dir, ledger_has_entries=True).public
    return None


def iter_entries(session: Session, batch: int = 2000) -> Iterable[EntryView]:
    """Every entry in ``seq`` order, as detached copies, in batches."""
    last = 0
    while True:
        rows = session.scalars(
            select(LedgerEntry).where(LedgerEntry.seq > last).order_by(LedgerEntry.seq).limit(batch)
        ).all()
        if not rows:
            return
        for row in rows:
            yield EntryView.of(row)
        last = rows[-1].seq


def verify_database(
    session: Session, data_dir: Path, *, check_artifacts: bool = True
) -> VerifyReport:
    """Verify the whole stored ledger, including artifact files on disk."""
    from adjudicator.models import Artifact

    key = stored_public_key(data_dir)
    if key is None:
        if has_entries(session):
            return VerifyReport(
                ok=False,
                checked=0,
                artifacts_checked=0,
                head_seq=None,
                head_hash=None,
                broken_seq=1,
                message="The ledger has entries but no signing key was found in data/keys. "
                "Restore data/keys from a backup.",
            )
        return VerifyReport(True, 0, 0, None, None, message="The ledger is empty.")
    check: ArtifactCheck | None = None
    if check_artifacts:
        paths = dict(session.execute(select(Artifact.sha256, Artifact.storage_path)).all())
        check = file_artifact_check(data_dir, paths)
    return verify_entries(iter_entries(session), key, check)
