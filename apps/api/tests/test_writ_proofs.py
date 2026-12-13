"""Writs that prove their entries (v3 M3): Merkle proofs, checkpoint, timestamp, and
verify.html agreeing with verify.py (run under Node; Playwright runs it in a browser).

Most tests re-sign the manifest after changing the ledger files, so the manifest and
file hashes are valid and only the ledger check can catch the change.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import checkpoints, demo, demo_tsa, merkle, timestamping, writ_verify
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.dockets import get_framework
from adjudicator.frameworks import sync_catalogs
from adjudicator.keys import load_or_create
from adjudicator.ledger import append
from adjudicator.models import LedgerEntry, Tenant
from adjudicator.provenance import canonical_bytes
from adjudicator.writ import collect, export_writ, parse_period
from adjudicator.writ_verify import verify_writ

BUNDLE = load_bundle(get_settings().catalog_dir)
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PERIOD = ("2026-09-01", "2026-11-29")
V1_SAMPLE = Path(__file__).resolve().parents[3] / "fixtures/contract/writ/v1/sample-writ-v1.zip"


@pytest.fixture
def story(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    return session


def _tenant(session: Session) -> Tenant:
    return session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()


def _export(session: Session, data_dir: Path) -> bytes:
    return export_writ(
        session,
        data_dir=data_dir,
        tenant=_tenant(session),
        framework=get_framework(session, "nist-csf-2"),
        period=parse_period(*PERIOD, today=NOW.date()),
        include_raw=False,
        actor="owner via tests",
        now=NOW,
    ).data


def _members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _resign(members: dict[str, bytes], data_dir: Path) -> bytes:
    """Re-hash every file and re-sign the manifest with the ledger key, then zip."""
    manifest = json.loads(members["manifest.json"])
    files = {k: v for k, v in members.items() if k != "manifest.json"}
    manifest["files"] = [
        {"path": p, "sha256": hashlib.sha256(d).hexdigest(), "bytes": len(d)}
        for p, d in sorted(files.items())
    ]
    manifest.pop("signature", None)
    key = load_or_create(data_dir, ledger_has_entries=True)
    manifest["signature"] = key.sign_hex(canonical_bytes(manifest))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, data in sorted(files.items()):
            archive.writestr(name, data)
    return buffer.getvalue()


def _entries(members: dict[str, bytes]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in members["ledger/entries.jsonl"].splitlines()]


def _with_entries(members: dict[str, bytes], entries: list[dict[str, Any]]) -> dict[str, bytes]:
    data = b"".join(canonical_bytes(e) + b"\n" for e in entries)
    return {**members, "ledger/entries.jsonl": data}


def _check(tmp_path: Path, data: bytes) -> writ_verify.Report:
    path = tmp_path / "writ.zip"
    path.write_bytes(data)
    return verify_writ(path)


def test_resigning_an_untouched_writ_still_verifies(
    story: Session, data_dir: Path, tmp_path: Path
) -> None:
    members = _members(_export(story, data_dir))
    assert _check(tmp_path, _resign(members, data_dir)).ok


def test_every_entry_has_a_proof_that_checks(story: Session, data_dir: Path) -> None:
    members = _members(_export(story, data_dir))
    point = json.loads(members["ledger/checkpoint.json"])["checkpoint"]
    size, root = point["payload"]["treeSize"], bytes.fromhex(point["payload"]["rootHash"])
    for entry in _entries(members):
        proof = [bytes.fromhex(p) for p in entry["proof"]]
        leaf = merkle.leaf_hash(entry["entryHash"])
        assert merkle.verify_inclusion(entry["seq"] - 1, size, leaf, proof, root)
        # The verifier's own copy of RFC 9162 agrees with merkle.py.
        assert writ_verify.inclusion_ok(entry["seq"] - 1, size, leaf, proof, root)


@pytest.mark.parametrize("n", [1, 2, 3, 7, 8, 9, 33])
def test_verifier_inclusion_matches_merkle_module(n: int) -> None:
    leaves = [merkle.leaf_hash(hashlib.sha256(bytes([i])).hexdigest()) for i in range(n)]
    tree = merkle.Tree(leaves)
    for i in range(n):
        proof = tree.inclusion_proof(i)
        assert writ_verify.inclusion_ok(i, n, leaves[i], proof, tree.root())
        assert not writ_verify.inclusion_ok(i + n, n, leaves[i], proof, tree.root())
        if proof:
            bad = [bytes(32), *proof[1:]]
            assert not writ_verify.inclusion_ok(i, n, leaves[i], bad, tree.root())


def test_a_wrong_proof_is_caught(story: Session, data_dir: Path, tmp_path: Path) -> None:
    members = _members(_export(story, data_dir))
    entries = _entries(members)
    entries[3]["proof"][0] = "00" * 32
    report = _check(tmp_path, _resign(_with_entries(members, entries), data_dir))
    assert not report.ok
    assert report.message == (
        f"ledger/entries.jsonl: entry {entries[3]['seq']}: its Merkle proof doesn't lead to "
        "the checkpoint."
    )


def test_a_changed_payload_is_caught(story: Session, data_dir: Path, tmp_path: Path) -> None:
    members = _members(_export(story, data_dir))
    entries = _entries(members)
    target = next(e for e in entries if e["type"] == "run.imported")
    target["payload"]["runId"] = "00000000-0000-0000-0000-000000000000"
    report = _check(tmp_path, _resign(_with_entries(members, entries), data_dir))
    assert not report.ok and "payload was changed" in report.message


def test_an_invented_entry_is_caught(story: Session, data_dir: Path, tmp_path: Path) -> None:
    """Even signed with the right key, an entry that isn't in the tree has no proof."""
    members = _members(_export(story, data_dir))
    entries = _entries(members)
    point = json.loads(members["ledger/checkpoint.json"])["checkpoint"]
    key = load_or_create(data_dir, ledger_has_entries=True)
    fake = dict(entries[-1])
    fake["payload"] = {"note": "made up"}
    fake["payloadSha256"] = hashlib.sha256(canonical_bytes(fake["payload"])).hexdigest()
    fake["entryHash"] = writ_verify._entry_hash(fake)
    fake["signature"] = key.sign_hex(fake["entryHash"].encode("ascii"))
    entries[-1] = fake
    report = _check(tmp_path, _resign(_with_entries(members, entries), data_dir))
    assert not report.ok and "Merkle proof" in report.message
    assert point["payload"]["treeSize"] >= fake["seq"]


def test_an_entry_beyond_the_checkpoint_is_refused(
    story: Session, data_dir: Path, tmp_path: Path
) -> None:
    members = _members(_export(story, data_dir))
    entries = _entries(members)
    size = json.loads(members["ledger/checkpoint.json"])["checkpoint"]["payload"]["treeSize"]
    entries.append({**entries[-1], "seq": size + 5})
    report = _check(tmp_path, _resign(_with_entries(members, entries), data_dir))
    assert not report.ok and "isn't an entry in the checkpoint" in report.message


def test_a_dropped_index_entry_is_caught(story: Session, data_dir: Path, tmp_path: Path) -> None:
    """Leaving out the entry that backs a run makes the run unbacked."""
    members = _members(_export(story, data_dir))
    entries = [e for e in _entries(members) if e["type"] != "run.imported"]
    report = _check(tmp_path, _resign(_with_entries(members, entries), data_dir))
    assert not report.ok and "not backed by a run.imported entry" in report.message


def test_a_changed_checkpoint_is_caught(story: Session, data_dir: Path, tmp_path: Path) -> None:
    members = _members(_export(story, data_dir))
    doc = json.loads(members["ledger/checkpoint.json"])
    doc["checkpoint"]["payload"]["rootHash"] = "11" * 32
    changed = {**members, "ledger/checkpoint.json": json.dumps(doc).encode()}
    report = _check(tmp_path, _resign(changed, data_dir))
    assert not report.ok and "the checkpoint: the payload was changed" in report.message


def test_the_manifest_must_name_the_checkpoint(
    story: Session, data_dir: Path, tmp_path: Path
) -> None:
    members = _members(_export(story, data_dir))
    manifest = json.loads(members["manifest.json"])
    manifest["ledger"]["treeSize"] -= 1
    report = _check(
        tmp_path,
        _resign({**members, "manifest.json": json.dumps(manifest).encode()}, data_dir),
    )
    assert not report.ok and "doesn't match the checkpoint the manifest records" in report.message


def test_preview_without_a_checkpoint_writes_nothing(story: Session, data_dir: Path) -> None:
    before = story.scalar(select(LedgerEntry.seq).order_by(LedgerEntry.seq.desc()).limit(1))
    content = collect(
        story,
        data_dir=data_dir,
        tenant=_tenant(story),
        framework=get_framework(story, "nist-csf-2"),
        period=parse_period(*PERIOD, today=NOW.date()),
        now=NOW,
    )
    after = story.scalar(select(LedgerEntry.seq).order_by(LedgerEntry.seq.desc()).limit(1))
    assert after == before and content.checkpoint_entry is None
    assert content.tree_size == before


def test_a_timestamped_checkpoint_travels_with_the_writ(
    story: Session, data_dir: Path, tmp_path: Path
) -> None:
    tsa = demo_tsa.load_or_create(tmp_path / "tsa")
    record = timestamping.timestamp(
        story,
        data_dir=data_dir,
        actor="tests",
        respond=tsa.respond,
        roots=[tsa.root],
        tsa_url="demo:",
    )
    data = _export(story, data_dir)
    members = _members(data)
    manifest = json.loads(members["manifest.json"])
    assert manifest["ledger"]["timestamped"] is True
    assert manifest["ledger"]["checkpointSeq"] == record.checkpoint_seq
    token = members["ledger/timestamp.tst"]
    assert writ_verify.token_imprint(token).hex() == record.checkpoint_hash
    report = _check(tmp_path, data)
    assert report.ok, report.message
    assert any("timestamped by" in note for note in report.notes)
    assert "openssl ts -verify -token_in" in members["README.txt"].decode()
    assert record.checkpoint_hash in members["README.txt"].decode()

    # A token for a different hash is caught, even re-signed.
    other = demo_tsa.load_or_create(tmp_path / "tsa")
    from adjudicator import timestamps as ts

    wrong = ts.token_from_response(
        other.respond(ts.build_request(hashlib.sha256(b"x").digest(), 1))
    )
    doc = json.loads(members["ledger/checkpoint.json"])
    doc["timestamp"]["payload"]["artifactSha256"] = hashlib.sha256(wrong).hexdigest()
    swapped = {**members, "ledger/timestamp.tst": wrong}
    report = _check(tmp_path, _resign(swapped, data_dir))
    assert not report.ok and "timestamp.tst: doesn't match the hash recorded" in report.message


def test_export_reuses_a_current_checkpoint(story: Session, data_dir: Path) -> None:
    first = checkpoints.create(story, data_dir=data_dir, actor="tests")
    members = _members(_export(story, data_dir))
    assert json.loads(members["manifest.json"])["ledger"]["checkpointSeq"] == first.seq


def test_older_v1_writs_still_verify() -> None:
    report = verify_writ(V1_SAMPLE, expected_key_id="225b6e0849af2b32")
    assert report.ok, report.message
    assert "unbroken signed chain" in report.message


def test_token_imprint_refuses_junk() -> None:
    for junk in (b"", b"\x30\x03\x02\x01", b"\x30\x84\xff\xff\xff\xff"):
        with pytest.raises((ValueError, IndexError)):
            writ_verify.token_imprint(junk)


# ------------------------------------------------------------------ verify.html

ROOT = Path(__file__).resolve().parents[3]
HARNESS = ROOT / "scripts/writ/verify_html_node.mjs"
NODE = shutil.which("node")

needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


def _node(paths: list[Path], key_id: str | None) -> list[dict[str, object]]:
    args = [str(NODE), str(HARNESS)]
    if key_id:
        args += ["--key-id", key_id]
    out = subprocess.run(
        [*args, *map(str, paths)], capture_output=True, text=True, check=True, timeout=120
    )
    return [json.loads(line) for line in out.stdout.splitlines()]


def _python(path: Path, key_id: str | None) -> dict[str, object]:
    report = verify_writ(path, expected_key_id=key_id)
    return {"ok": report.ok, "message": report.message, "notes": report.notes}


def _odd_entry(session: Session, data_dir: Path) -> None:
    """An entry whose canonical JSON has big ints, astral keys and line separators.

    (The ledger refuses floats; verify.html still formats them as Python would.)"""
    text = "line" + chr(0x2028) + "sep" + chr(0x85) + "next " + chr(0x1F50F) + ' "q" \\ ' + chr(1)
    append(
        session,
        entry_type="tenant.created",
        tenant_id=_tenant(session).id,
        actor="tests",
        data_dir=data_dir,
        payload={
            "displayName": text,
            "weights": [0, -7, 123456789012345678901234567890],
            chr(0xE000) + "key": 1,
            chr(0x1F600) + "key": 2,
        },
    )
    session.commit()


@needs_node
def test_verify_html_matches_verify_py(story: Session, data_dir: Path, tmp_path: Path) -> None:
    _odd_entry(story, data_dir)
    tsa = demo_tsa.load_or_create(tmp_path / "tsa")
    timestamping.timestamp(
        story,
        data_dir=data_dir,
        actor="tests",
        respond=tsa.respond,
        roots=[tsa.root],
        tsa_url="demo:",
    )
    good = _export(story, data_dir)
    members = _members(good)
    key_id = json.loads(members["manifest.json"])["publicKey"]["keyId"]

    cases: dict[str, bytes] = {"good": good}
    cases["resigned"] = _resign(members, data_dir)
    changed = dict(members)
    changed["summary.html"] = members["summary.html"] + b" "

    def zipped(files: dict[str, bytes]) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        return buffer.getvalue()

    cases["edited-summary"] = zipped(changed)
    manifest = json.loads(members["manifest.json"])
    manifest["generatedBy"] = "someone else"
    cases["edited-manifest"] = zipped({**members, "manifest.json": json.dumps(manifest).encode()})
    cases["extra-file"] = zipped({**members, "extra.txt": b"hi"})
    cases["missing-file"] = zipped({k: v for k, v in members.items() if k != "runs.json"})

    entries = _entries(members)
    bad_proof = [dict(e) for e in entries]
    bad_proof[2] = {**bad_proof[2], "proof": ["00" * 32, *bad_proof[2]["proof"][1:]]}
    cases["bad-proof"] = _resign(_with_entries(members, bad_proof), data_dir)
    payload = [dict(e) for e in entries]
    payload[1] = {**payload[1], "payload": {**payload[1]["payload"], "extra": True}}
    cases["edited-payload"] = _resign(_with_entries(members, payload), data_dir)
    cases["dropped-run-entry"] = _resign(
        _with_entries(members, [e for e in entries if e["type"] != "run.imported"]), data_dir
    )
    doc = json.loads(members["ledger/checkpoint.json"])
    doc["checkpoint"]["payload"]["rootHash"] = "11" * 32
    cases["edited-checkpoint"] = _resign(
        {**members, "ledger/checkpoint.json": json.dumps(doc).encode()}, data_dir
    )
    other = members["ledger/timestamp.tst"][:-1] + bytes([members["ledger/timestamp.tst"][-1] ^ 1])
    doc = json.loads(members["ledger/checkpoint.json"])
    doc["timestamp"]["payload"]["artifactSha256"] = hashlib.sha256(other).hexdigest()
    cases["swapped-token"] = _resign(
        {
            **members,
            "ledger/timestamp.tst": other,
            "ledger/checkpoint.json": json.dumps(doc).encode(),
        },
        data_dir,
    )
    cases["not-a-zip"] = b"PK\x03\x04 not really"

    paths = []
    for name, data in cases.items():
        path = tmp_path / f"{name}.zip"
        path.write_bytes(data)
        paths.append(path)
    paths.append(V1_SAMPLE)

    for key in (key_id, None, "0000000000000000"):
        browser = _node(paths, key)
        for path, got in zip(paths, browser, strict=True):
            want = _python(path, key)
            if path.stem == "not-a-zip":
                assert got["ok"] is False and want["ok"] is False
                continue
            if path == V1_SAMPLE and key == key_id:
                continue  # signed by the demo key, not this test's key
            assert got == want, path.stem

    good_report = _python(paths[0], key_id)
    assert good_report["ok"] and any("timestamped by" in n for n in good_report["notes"])
    assert writ_verify.FORMAT == "adjudicator-writ/2"


@needs_node
def test_canonical_json_matches_python_for_floats() -> None:
    """pyFloatRepr in verify.html formats floats the way Python's repr does."""
    values = [
        0.1,
        1e16,
        1.5e-7,
        2.5,
        -0.0,
        100.0,
        1e-5,
        0.0001,
        123456.789,
        1e22,
        5e-324,
        1.7976931348623157e308,
    ]
    script = (
        "const html = require('fs').readFileSync(process.argv[1], 'utf8');"
        "const src = html.match(/<script>([\\s\\S]*?)<\\/script>/)[1];"
        "const m = src.match(/function pyFloatRepr[\\s\\S]*?\\n  }\\n/)[0];"
        "class WritProblem extends Error {};"
        "const f = new Function('WritProblem', m + 'return pyFloatRepr;')(WritProblem);"
        "console.log(JSON.stringify(JSON.parse(process.argv[2]).map(f)));"
    )
    html = ROOT / "apps/api/adjudicator/writ_verify.html"
    out = subprocess.run(
        [str(NODE), "-e", script, str(html), json.dumps(values)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    got = json.loads(out.stdout)
    assert got == [repr(v) for v in values]


def test_verify_html_csp_is_pinned_to_its_hashes() -> None:
    import sys

    script = ROOT / "scripts/writ/pin_verify_html_csp.py"
    result = subprocess.run(
        [sys.executable, str(script), "--check"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout
    page = (ROOT / "apps/api/adjudicator/writ_verify.html").read_text(encoding="utf-8")
    assert "unsafe-inline" not in page and "http" not in page.split("<script>")[1]
