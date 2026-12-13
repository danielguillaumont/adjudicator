"""RFC 3161 timestamps on checkpoints (v3 M2, ADR 0024). No network: a fictional
in-process TSA answers, and an httpx mock stands in for a remote one."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import cli, demo_tsa, der, ledger, timestamping
from adjudicator import timestamps as ts
from adjudicator.config import get_settings
from adjudicator.importer import import_run
from adjudicator.models import Artifact, LedgerEntry

ROOT = Path(__file__).resolve().parents[3]
STORY_DIR = ROOT / "fixtures" / "harbourline"
DIGEST = hashlib.sha256(b"checkpoint").digest()


@pytest.fixture
def tsa(tmp_path: Path) -> demo_tsa.DemoTsa:
    return demo_tsa.load_or_create(tmp_path / "tsa")


def _token(tsa: demo_tsa.DemoTsa, nonce: int = 7, digest: bytes = DIGEST) -> bytes:
    return ts.token_from_response(tsa.respond(ts.build_request(digest, nonce)))


def test_request_is_only_a_hash_and_a_nonce() -> None:
    fields = der.parse(ts.build_request(DIGEST, 42)).children()
    assert der.decode_int(fields[0]) == 1
    algorithm, hashed = fields[1].children()
    assert ts._alg_oid(algorithm) == ts.OID_SHA256 and hashed.value == DIGEST
    assert der.decode_int(fields[2]) == 42 and der.decode_bool(fields[3])
    with pytest.raises(ts.TimestampError, match="32 bytes"):
        ts.build_request(b"short", 1)


def test_a_token_verifies(tsa: demo_tsa.DemoTsa) -> None:
    got = ts.verify_token(_token(tsa), digest=DIGEST, nonce=7, roots=[tsa.root])
    assert got.tsa == demo_tsa.TSA_NAME and got.nonce == 7 and got.policy == demo_tsa.POLICY
    assert abs((datetime.now(UTC) - got.gen_time).total_seconds()) < 60


def test_refusals(tsa: demo_tsa.DemoTsa, tmp_path: Path) -> None:
    token = _token(tsa)
    with pytest.raises(ts.TimestampError, match="different hash"):
        ts.verify_token(token, digest=hashlib.sha256(b"other").digest(), roots=[tsa.root])
    with pytest.raises(ts.TimestampError, match="nonce"):
        ts.verify_token(token, digest=DIGEST, nonce=8, roots=[tsa.root])
    stranger = demo_tsa.load_or_create(tmp_path / "other")
    with pytest.raises(ts.TimestampError, match="trusted root"):
        ts.verify_token(token, digest=DIGEST, roots=[stranger.root])
    with pytest.raises(ts.TimestampError, match="No trusted TSA root"):
        ts.verify_token(token, digest=DIGEST, roots=[])


def test_tampering_is_caught(tsa: demo_tsa.DemoTsa) -> None:
    token = _token(tsa)
    # Move genTime: the TSTInfo no longer matches the signed message digest.
    stamp = datetime.now(UTC).strftime("%Y%m%d").encode()
    moved = token.replace(stamp, b"19990101", 1)
    assert moved != token
    with pytest.raises(ts.TimestampError, match="message digest"):
        ts.verify_token(moved, digest=DIGEST, roots=[tsa.root])
    # Flip a byte of the signature (the last bytes of the token).
    broken = token[:-3] + bytes([token[-3] ^ 0x01]) + token[-2:]
    with pytest.raises(ts.TimestampError):
        ts.verify_token(broken, digest=DIGEST, roots=[tsa.root])
    with pytest.raises(ts.TimestampError, match=r"malformed|isn't"):
        ts.verify_token(b"\x30\x03\x02\x01\x00", digest=DIGEST, roots=[tsa.root])


def test_status_and_garbage_responses() -> None:
    rejected = der.seq(der.seq(der.integer(2)))
    with pytest.raises(ts.TimestampError, match="rejected"):
        ts.token_from_response(rejected)
    with pytest.raises(ts.TimestampError, match="sent no token"):
        ts.token_from_response(der.seq(der.seq(der.integer(0))))
    with pytest.raises(ts.TimestampError, match="isn't a timestamp response"):
        ts.token_from_response(b"<html>nope</html>")


def test_pem_bundles_with_text(tsa: demo_tsa.DemoTsa) -> None:
    pem = b"IdenTrust root, published 2026\n" + tsa.root_pem() + b"\ntrailer\n"
    assert ts.load_certificates(pem)[0] == tsa.root
    with pytest.raises(ts.TimestampError, match="No certificate"):
        ts.load_certificates(b"nothing here")


# ------------------------------------------------------------------ in the ledger


def _seed(session: Session, data_dir: Path) -> None:
    story = json.loads((STORY_DIR / "story.json").read_text(encoding="utf-8"))
    for entry in story["files"][:4]:
        import_run(
            session,
            tool=entry["tool"],
            data=(STORY_DIR / entry["path"]).read_bytes(),
            data_dir=data_dir,
        )


def test_timestamping_a_checkpoint(engine: Engine, data_dir: Path, tsa: demo_tsa.DemoTsa) -> None:
    sent: list[bytes] = []

    def respond(request: bytes) -> bytes:
        sent.append(request)
        return tsa.respond(request)

    with Session(engine) as session:
        _seed(session, data_dir)
        record = timestamping.timestamp(
            session, data_dir=data_dir, actor="t", respond=respond, roots=[tsa.root], tsa_url="x"
        )
        # Only the checkpoint entry's hash went out.
        checkpoint = session.get(LedgerEntry, record.checkpoint_seq)
        assert checkpoint is not None
        hashed = der.parse(sent[0]).children()[1].children()[1].value
        assert hashed == bytes.fromhex(checkpoint.entry_hash) and len(sent[0]) < 80
        # Asking again for the same checkpoint adds nothing.
        again = timestamping.timestamp(
            session, data_dir=data_dir, actor="t", respond=respond, roots=[tsa.root], tsa_url="x"
        )
        assert again.seq == record.seq and len(sent) == 1
        (check,) = timestamping.verify_all(session, data_dir, [tsa.root])
        assert check.ok and demo_tsa.TSA_NAME in check.message
        assert ledger.verify_database(session, data_dir).ok
        # Tamper with the stored token file: both checks notice.
        artifact = session.get(Artifact, record.token_sha256)
        assert artifact is not None
        path = data_dir / artifact.storage_path
        path.chmod(0o600)
        path.write_bytes(path.read_bytes()[:-1] + b"\x00")
        assert not ledger.verify_database(session, data_dir).ok
        (check,) = timestamping.verify_all(session, data_dir, [tsa.root])
        assert not check.ok


def test_a_bad_token_is_never_stored(
    engine: Engine, data_dir: Path, tsa: demo_tsa.DemoTsa, tmp_path: Path
) -> None:
    stranger = demo_tsa.load_or_create(tmp_path / "stranger")
    with Session(engine) as session:
        _seed(session, data_dir)
        with pytest.raises(ts.TimestampError):
            timestamping.timestamp(
                session,
                data_dir=data_dir,
                actor="t",
                respond=stranger.respond,
                roots=[tsa.root],
                tsa_url="x",
            )
        session.rollback()
        assert timestamping.all_timestamps(session) == []


def test_http_responder_sends_only_the_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"reply")

    respond = timestamping.http_responder(
        "https://tsa.example/tsr", 5, httpx.MockTransport(handler)
    )
    assert respond(b"query") == b"reply"
    assert seen[0].content == b"query"
    assert seen[0].headers["content-type"] == "application/timestamp-query"
    failing = timestamping.http_responder(
        "https://tsa.example/tsr", 5, httpx.MockTransport(lambda r: httpx.Response(503))
    )
    with pytest.raises(ts.TimestampError, match="HTTP 503"):
        failing(b"query")


def test_cli_and_api(
    engine: Engine,
    data_dir: Path,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with Session(engine) as session:
        _seed(session, data_dir)
    # Off by default: nothing is sent anywhere.
    assert cli.main(["ledger", "timestamp"]) == 1
    assert "Timestamps are off" in capsys.readouterr().err
    assert client.post("/api/ledger/timestamps").status_code == 409
    assert client.get("/api/ledger/checkpoints").json()["timestampsEnabled"] is False
    # On, with the fictional TSA standing in for the remote one.
    tsa = demo_tsa.load_or_create(data_dir)
    monkeypatch.setenv("ADJ_TSA_URL", "https://tsa.example/tsr")
    get_settings.cache_clear()
    monkeypatch.setattr(timestamping, "http_responder", lambda url, timeout: tsa.respond)
    assert cli.main(["ledger", "timestamp"]) == 0
    assert demo_tsa.TSA_NAME in capsys.readouterr().out
    assert cli.main(["ledger", "verify-timestamps"]) == 0
    assert capsys.readouterr().out.startswith("ok")
    body = client.get("/api/ledger/checkpoints").json()
    assert body["timestampsEnabled"] is True
    (stamp,) = body["timestamps"]
    assert stamp["verified"] and stamp["tsa"] == demo_tsa.TSA_NAME
    entry_types = client.get("/api/ledger?limit=5").json()["entryTypes"]
    assert entry_types["ledger.timestamped"] == "Checkpoint timestamped (RFC 3161)"
    stored = None
    with Session(engine) as session:
        stored = session.scalar(
            select(LedgerEntry).where(LedgerEntry.entry_type == "ledger.timestamped")
        )
    assert stored is not None and set(stored.payload) >= {
        "checkpointHash",
        "genTime",
        "artifactSha256",
    }
