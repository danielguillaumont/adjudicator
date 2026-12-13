"""Timestamp ledger checkpoints with an RFC 3161 TSA (v3 M2, ADR 0024). Opt-in.

Only the checkpoint entry's 32-byte hash is sent. The token is verified before it is
stored; it is kept as an artifact and recorded in a ``ledger.timestamped`` entry, so the
ledger's own verification also checks the token file is unchanged. ``verify_all`` re-checks
every token offline against trusted roots.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import httpx
from cryptography import x509
from sqlalchemy import select
from sqlalchemy.orm import Session

from adjudicator import checkpoints, ledger
from adjudicator import timestamps as ts
from adjudicator.artifacts import read_blob, store_artifact
from adjudicator.models import Artifact, LedgerEntry

TIMESTAMPED: Final = "ledger.timestamped"
MEDIA_TYPE: Final = "application/timestamp-reply"

Respond = Callable[[bytes], bytes]


class TimestampingOff(ValueError):
    pass


@dataclass(frozen=True)
class TimestampRecord:
    seq: int
    checkpoint_seq: int
    checkpoint_hash: str
    tsa: str
    tsa_url: str
    gen_time: str
    serial: str
    token_sha256: str


def _record(entry: LedgerEntry) -> TimestampRecord:
    p = entry.payload
    return TimestampRecord(
        seq=entry.seq,
        checkpoint_seq=int(p["checkpointSeq"]),
        checkpoint_hash=str(p["checkpointHash"]),
        tsa=str(p["tsa"]),
        tsa_url=str(p.get("tsaUrl") or ""),
        gen_time=str(p["genTime"]),
        serial=str(p["serial"]),
        token_sha256=str(p["artifactSha256"]),
    )


def http_responder(
    url: str, timeout: float, transport: httpx.BaseTransport | None = None
) -> Respond:
    """POST a TimeStampReq to ``url`` (RFC 3161 §3.4). The request holds only a hash."""

    def respond(request: bytes) -> bytes:
        try:
            with httpx.Client(
                timeout=timeout, transport=transport, follow_redirects=False
            ) as client:
                response = client.post(
                    url,
                    content=request,
                    headers={
                        "Content-Type": "application/timestamp-query",
                        "Accept": "application/timestamp-reply",
                    },
                )
        except httpx.HTTPError as error:
            raise ts.TimestampError(f"Couldn't reach the TSA at {url} ({error}).") from None
        if response.status_code != 200:
            raise ts.TimestampError(f"The TSA answered HTTP {response.status_code}.")
        if len(response.content) > ts.MAX_RESPONSE_BYTES:
            raise ts.TimestampError("The TSA's response is too large.")
        return response.content

    return respond


def timestamp(
    session: Session,
    *,
    data_dir: Path,
    actor: str,
    respond: Respond,
    roots: Sequence[x509.Certificate],
    tsa_url: str,
    checkpoint_seq: int | None = None,
) -> TimestampRecord:
    """Timestamp a checkpoint (the latest, made now if needed). Commits."""
    if checkpoint_seq is None:
        last = session.scalar(select(LedgerEntry).order_by(LedgerEntry.seq.desc()).limit(1))
        if (
            last is not None
            and last.entry_type == TIMESTAMPED
            and last.payload.get("checkpointSeq") == last.seq - 1
        ):
            # Nothing since the last checkpoint and its timestamp: don't go round again.
            return _record(last)
        head = checkpoints.create(session, data_dir=data_dir, actor=actor)
        checkpoint_seq = head.seq
    entry = session.get(LedgerEntry, checkpoint_seq)
    if entry is None or entry.entry_type != checkpoints.CHECKPOINT:
        raise checkpoints.CheckpointProblem(f"Entry {checkpoint_seq} isn't a checkpoint.")
    existing = session.scalar(
        select(LedgerEntry)
        .where(LedgerEntry.entry_type == TIMESTAMPED)
        .order_by(LedgerEntry.seq.desc())
    )
    if existing is not None and existing.payload.get("checkpointSeq") == checkpoint_seq:
        return _record(existing)
    digest = bytes.fromhex(entry.entry_hash)
    nonce = ts.new_nonce()
    token = ts.token_from_response(respond(ts.build_request(digest, nonce)))
    verified = ts.verify_token(token, digest=digest, nonce=nonce, roots=roots)
    artifact = store_artifact(session, data_dir, token, MEDIA_TYPE)
    stored = ledger.append(
        session,
        entry_type=TIMESTAMPED,
        payload={
            "checkpointSeq": checkpoint_seq,
            "checkpointHash": entry.entry_hash,
            "tsa": verified.tsa,
            "tsaUrl": tsa_url,
            "genTime": verified.gen_time.isoformat(),
            "serial": str(verified.serial),
            "policy": verified.policy,
            "artifactSha256": artifact.sha256,
        },
        actor=actor,
        data_dir=data_dir,
    )
    session.commit()
    return _record(stored)


def all_timestamps(session: Session) -> list[TimestampRecord]:
    rows = session.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == TIMESTAMPED).order_by(LedgerEntry.seq)
    )
    return [_record(r) for r in rows]


@dataclass(frozen=True)
class TokenCheck:
    seq: int
    ok: bool
    message: str


def verify_all(
    session: Session, data_dir: Path, roots: Sequence[x509.Certificate]
) -> list[TokenCheck]:
    """Re-verify every stored token offline: the token, and that it names the hash the
    checkpoint entry still has."""
    results: list[TokenCheck] = []
    for record in all_timestamps(session):
        checkpoint = session.get(LedgerEntry, record.checkpoint_seq)
        if checkpoint is None or checkpoint.entry_hash != record.checkpoint_hash:
            results.append(TokenCheck(record.seq, False, "The checkpoint it names has changed."))
            continue
        try:
            artifact = session.get(Artifact, record.token_sha256)
            if artifact is None:
                raise ValueError("The token file is missing.")
            token = read_blob(data_dir, artifact)
            verified = ts.verify_token(
                token, digest=bytes.fromhex(record.checkpoint_hash), roots=roots
            )
        except (ts.TimestampError, OSError, ValueError) as error:
            results.append(TokenCheck(record.seq, False, str(error)))
            continue
        results.append(
            TokenCheck(
                record.seq,
                True,
                f"Checkpoint {record.checkpoint_seq} existed by {verified.gen_time.isoformat()} "
                f"({verified.tsa}).",
            )
        )
    return results


def configured_roots(data_dir: Path, tsa_roots: Path | None) -> list[x509.Certificate]:
    """Trusted TSA roots: the configured PEM file (ADJ_TSA_ROOTS), plus the fictional
    demo root if this installation ran the demo seed (it only ever signs demo checkpoints)."""
    from adjudicator import demo_tsa

    roots: list[x509.Certificate] = []
    if tsa_roots is not None and tsa_roots.is_file():
        roots.extend(ts.load_certificates(tsa_roots.read_bytes()))
    demo_root = demo_tsa.root_path(data_dir)
    if demo_root.is_file():
        roots.extend(ts.load_certificates(demo_root.read_bytes()))
    return roots


OFF_MESSAGE: Final = (
    "Timestamps are off. Set ADJ_TSA_URL to an RFC 3161 TSA and ADJ_TSA_ROOTS to its root "
    "certificate (PEM); only a checkpoint's 32-byte hash is sent. See docs/timestamps.md."
)


def timestamp_with_settings(
    session: Session, *, actor: str, checkpoint_seq: int | None = None
) -> TimestampRecord:
    from adjudicator.config import get_settings

    settings = get_settings()
    if not settings.tsa_url:
        raise TimestampingOff(OFF_MESSAGE)
    roots = configured_roots(settings.data_dir, settings.tsa_roots)
    return timestamp(
        session,
        data_dir=settings.data_dir,
        actor=actor,
        respond=http_responder(settings.tsa_url, settings.tsa_timeout_seconds),
        roots=roots,
        tsa_url=settings.tsa_url,
        checkpoint_seq=checkpoint_seq,
    )
