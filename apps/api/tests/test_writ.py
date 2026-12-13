"""Writs (evidence packs): export, offline verification and tamper detection (Phase 7)."""

from __future__ import annotations

import ast
import io
import json
import subprocess
import sys
import zipfile
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo, writ_verify
from adjudicator.catalogs import load_bundle
from adjudicator.cli import main as cli_main
from adjudicator.config import get_settings
from adjudicator.dockets import get_control, get_framework, record_ruling
from adjudicator.frameworks import sync_catalogs
from adjudicator.ledger import append
from adjudicator.models import Framework, LedgerEntry, Tenant
from adjudicator.provenance import canonical_bytes
from adjudicator.writ import ExportedWrit, WritRefused, export_writ, parse_period
from adjudicator.writ_verify import verify_writ

BUNDLE = load_bundle(get_settings().catalog_dir)
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PERIOD = ("2026-09-01", "2026-11-29")


@pytest.fixture
def story(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_rulings(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_exceptions(session, data_dir, demo.FIXTURE_DIR)
    return session


def _tenant(session: Session) -> Tenant:
    return session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()


def _export(
    session: Session, data_dir: Path, framework: str = "nist-csf-2", *, include_raw: bool = False
) -> ExportedWrit:
    return export_writ(
        session,
        data_dir=data_dir,
        tenant=_tenant(session),
        framework=get_framework(session, framework),
        period=parse_period(*PERIOD, today=NOW.date()),
        include_raw=include_raw,
        actor="owner via tests",
        now=NOW,
    )


def _save(tmp_path: Path, data: bytes, name: str = "writ.zip") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _rezip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


# ------------------------------------------------------------------ round trip


def test_export_then_verify_passes(story: Session, data_dir: Path, tmp_path: Path) -> None:
    head_before = story.scalar(select(LedgerEntry.seq).order_by(LedgerEntry.seq.desc()).limit(1))
    writ = _export(story, data_dir)
    report = verify_writ(_save(tmp_path, writ.data))
    assert report.ok, report.message
    assert report.message.startswith("Writ verified:")

    manifest = writ.manifest
    assert manifest["format"] == "adjudicator-writ/2"
    # Export checkpoints every entry so far, then the writ is proven against it.
    checkpoint = story.get(LedgerEntry, manifest["ledger"]["checkpointSeq"])
    assert checkpoint is not None and checkpoint.entry_type == "ledger.checkpoint"
    assert checkpoint.seq == head_before + 1
    assert manifest["ledger"]["treeSize"] == head_before
    assert manifest["ledger"]["rootHash"] == checkpoint.payload["rootHash"]
    assert manifest["ledger"]["timestamped"] is False
    assert "proven in checkpoint" in report.message
    assert manifest["period"] == {
        "from": "2026-09-01",
        "to": "2026-11-29",
        "statusAt": "2026-11-29T23:59:59.999999+00:00",
    }
    assert manifest["redacted"] is True and manifest["includesRaw"] is False
    assert "PRIVATE" not in json.dumps(manifest)

    # The export itself is ledgered after the head it covers.
    entry = story.get(LedgerEntry, writ.ledger_seq)
    assert entry is not None and entry.entry_type == "writ.exported"
    assert entry.seq == head_before + 2
    assert entry.payload["checkpointSeq"] == head_before + 1
    names = set(_members(writ.data))
    assert {
        "manifest.json",
        "summary.html",
        "verify.py",
        "verify.html",
        "ledger/entries.jsonl",
        "ledger/checkpoint.json",
    } <= names
    assert "ledger/timestamp.tst" not in names
    assert not any(name.startswith("raw/") for name in names)


def test_writ_covers_the_story(story: Session, data_dir: Path) -> None:
    members = _members(_export(story, data_dir).data)
    controls = {c["ref"]: c for c in json.loads(members["controls.json"])}
    assert controls["PR.AA-03"]["statusAtStart"]["status"] == "no_evidence"
    assert controls["PR.AA-03"]["resultCount"] > 0
    results = json.loads(members["controls/PR.AA-03/results.json"])
    mfa = [r for r in results if r["checkRef"] == "maester:MT.1007" and r["outcome"] == "fail"]
    assert [r["executedAt"][:10] for r in mfa] == ["2026-10-01", "2026-10-02", "2026-10-03"]

    # The day-25 ruling is in force at the end, and stale with a reason.
    (ruling,) = json.loads(members["rulings.json"])
    assert ruling["controlRef"] == "PR.AA-03" and ruling["inForceAtEnd"] is True
    assert ruling["stateAtEnd"] == "stale" and ruling["staleReasons"]
    assert ruling["noteRedacted"] is False

    runs = json.loads(members["runs.json"])
    assert len(runs) == 97  # every run of the 90-day story (days without runs are unknown)
    summary = members["summary.html"].decode()
    assert (
        "Maester</strong>: 85 runs; ran on 85 of 90 days, 5 unknown. It usually ran every day; "
        "longer gaps: 30 Oct 2026 to 3 Nov 2026." in summary
    )
    assert (
        "ScubaGear</strong>: 12 runs; ran on 12 of 90 days, 78 unknown. It usually ran every 7 days"
        in summary
    )


def test_exceptions_are_included_for_their_framework(story: Session, data_dir: Path) -> None:
    members = _members(_export(story, data_dir, "cisa-scuba").data)
    (exc,) = json.loads(members["exceptions.json"])
    assert exc["controlRef"] == "MS.AAD.1.1v1"
    assert exc["stateAtEnd"] == "expired"
    assert exc["ownerName"] == "IT lead (fictional)"


# ------------------------------------------------------------------ tampering


def test_changing_any_file_fails_and_names_it(
    story: Session, data_dir: Path, tmp_path: Path
) -> None:
    original = _members(_export(story, data_dir).data)
    assert len(original) > 10
    for name, data in original.items():
        tampered = dict(original)
        if name == "manifest.json":
            manifest = json.loads(data)
            manifest["period"]["from"] = "2026-09-02"
            tampered[name] = json.dumps(manifest).encode()
        else:
            tampered[name] = data + b" "
        report = verify_writ(_save(tmp_path, _rezip(tampered), "tampered.zip"))
        assert not report.ok, name
        assert report.message.startswith(f"{name}:"), (name, report.message)


def test_removed_or_added_files_are_named(story: Session, data_dir: Path, tmp_path: Path) -> None:
    original = _members(_export(story, data_dir).data)
    missing = {k: v for k, v in original.items() if k != "controls.json"}
    report = verify_writ(_save(tmp_path, _rezip(missing), "missing.zip"))
    assert not report.ok and report.message.startswith("controls.json: listed in the manifest")
    extra = {**original, "controls/PR.AA-03/extra.txt": b"added later"}
    report = verify_writ(_save(tmp_path, _rezip(extra), "extra.zip"))
    assert not report.ok and report.message.startswith("controls/PR.AA-03/extra.txt: in the zip")


def test_a_resigned_writ_is_caught_by_the_key_id(
    story: Session, data_dir: Path, tmp_path: Path
) -> None:
    writ = _export(story, data_dir)
    path = _save(tmp_path, writ.data)
    key_id = writ.manifest["publicKey"]["keyId"]
    assert verify_writ(path, expected_key_id=key_id).ok
    report = verify_writ(path, expected_key_id="0123456789abcdef")
    assert not report.ok and "not the expected key" in report.message


def test_unsafe_zip_paths_are_refused(tmp_path: Path) -> None:
    bad = _rezip({"manifest.json": b"{}", "../escape.txt": b"x"})
    report = verify_writ(_save(tmp_path, bad))
    assert not report.ok and report.message.startswith("../escape.txt: unsafe path")
    assert not verify_writ(_save(tmp_path, b"not a zip", "junk.zip")).ok


# ------------------------------------------------------------------ privacy


def test_other_tenants_are_left_out(story: Session, data_dir: Path, tmp_path: Path) -> None:
    other = Tenant(display_name="Other Practice (fictional)", primary_domain="other.example")
    story.add(other)
    story.flush()
    append(
        story,
        entry_type="tenant.created",
        tenant_id=other.id,
        actor="tests",
        data_dir=data_dir,
        payload={"displayName": other.display_name, "primaryDomain": other.primary_domain},
    )
    story.commit()
    writ = _export(story, data_dir)
    members = _members(writ.data)
    entries = [json.loads(line) for line in members["ledger/entries.jsonl"].splitlines()]
    other_seq = story.scalar(select(LedgerEntry.seq).where(LedgerEntry.tenant_id == other.id))
    assert other_seq not in {e["seq"] for e in entries}
    assert all(not e.get("sealed") and "proof" in e for e in entries)
    assert writ.manifest["ledger"]["omittedEntries"] == 1
    assert verify_writ(_save(tmp_path, writ.data)).ok
    for name, data in members.items():
        assert b"other.example" not in data and b"Other Practice" not in data, name


def test_notes_are_redacted_by_default(story: Session, data_dir: Path, tmp_path: Path) -> None:
    framework = get_framework(story, "nist-csf-2")
    record_ruling(
        story,
        tenant=_tenant(story),
        framework=framework,
        control=get_control(story, framework, "PR.AA-01"),
        decision="effective",
        note="Confirmed with alex.morgan@harbourline.example from 203.0.113.7.",
        freshness_days=90,
        actor="tests",
        data_dir=data_dir,
        now=datetime(2026, 11, 20, tzinfo=UTC),
    )
    writ = _export(story, data_dir)
    members = _members(writ.data)
    for name, data in members.items():
        assert b"alex.morgan" not in data and b"203.0.113.7" not in data, name
    ruling = next(r for r in json.loads(members["rulings.json"]) if r["controlRef"] == "PR.AA-01")
    assert ruling["noteRedacted"] is True and ruling["note"].startswith("Confirmed with user-")
    report = verify_writ(_save(tmp_path, writ.data))
    assert report.ok
    assert any("note is redacted" in note for note in report.notes)


def test_raw_output_only_on_request(story: Session, data_dir: Path, tmp_path: Path) -> None:
    writ = _export(story, data_dir, include_raw=True)
    members = _members(writ.data)
    raw = [name for name in members if name.startswith("raw/")]
    assert len(raw) == 97
    assert writ.manifest["includesRaw"] is True
    assert b"NOT\nredacted" in members["README.txt"]
    assert b"Contains unredacted data" in members["summary.html"]
    assert verify_writ(_save(tmp_path, writ.data)).ok
    runs = json.loads(members["runs.json"])
    assert {r["rawPath"] for r in runs} == set(raw)


# ------------------------------------------------------------------ summary


class _Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        self._in_style = tag == "style"

    def handle_endtag(self, tag: str) -> None:
        self._in_style = False

    def handle_data(self, data: str) -> None:
        if not self._in_style:
            self.text.append(data)


def test_summary_is_self_contained_and_has_no_score(story: Session, data_dir: Path) -> None:
    html = _members(_export(story, data_dir).data)["summary.html"].decode()
    parser = _Tags()
    parser.feed(html)
    tags = {tag for tag, _ in parser.tags}
    assert not tags & {"script", "link", "img", "iframe", "object", "embed", "form"}
    for _, attrs in parser.tags:
        for attr in ("src", "srcset", "action"):
            assert attr not in attrs
    assert "url(" not in html and "@import" not in html
    assert ("html", {"lang": "en"}) in parser.tags
    text = " ".join(parser.text)
    assert "%" not in text and "score" not in text.replace("no overall score", "")
    assert "Harbourline Dental Group (fictional)" in text


# ------------------------------------------------------------------ verifier


def test_verifier_imports_only_stdlib_and_cryptography() -> None:
    tree = ast.parse(Path(writ_verify.__file__).read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert roots - set(sys.stdlib_module_names) == {"cryptography"}


def test_verifier_canonical_json_matches_the_ledger() -> None:
    value = {"b": [1, "é", None, True], "a": {"z": "x", "y": 2}}
    assert writ_verify.canonical_bytes(value) == canonical_bytes(value)


def test_verify_py_runs_standalone(story: Session, data_dir: Path, tmp_path: Path) -> None:
    writ = _export(story, data_dir)
    folder = tmp_path / "auditor"
    folder.mkdir()
    (folder / "verify.py").write_bytes(_members(writ.data)["verify.py"])
    zip_path = _save(folder, writ.data)
    key_id = writ.manifest["publicKey"]["keyId"]
    done = subprocess.run(  # our own script with fixed arguments
        [sys.executable, "-I", "verify.py", zip_path.name, "--key-id", key_id],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("Writ verified:")


# ------------------------------------------------------------------ period


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        ("2026-11-02", "2026-11-01", "starts after it ends"),
        ("2026-11-01", "2026-12-01", "ends in the future"),
        ("2025-01-01", "2026-11-01", "at most 400"),
        ("01/09/2026", "2026-11-01", "must look like 2026-09-01"),
    ],
)
def test_period_problems_are_specific(start: str, end: str, message: str) -> None:
    with pytest.raises(WritRefused, match=message):
        parse_period(start, end, today=date(2026, 11, 30))


def test_an_empty_ledger_is_refused(engine: Engine, data_dir: Path) -> None:
    session = Session(engine)
    tenant = Tenant(display_name="Empty (fictional)", primary_domain="empty.example")
    framework = Framework(
        key="empty", name="Empty", version="1", licence="test", text_included=False
    )
    session.add_all([tenant, framework])
    session.commit()
    with pytest.raises(WritRefused, match="ledger is empty"):
        export_writ(
            session,
            data_dir=data_dir,
            tenant=tenant,
            framework=framework,
            period=parse_period(*PERIOD, today=NOW.date()),
            include_raw=False,
            actor="tests",
            now=NOW,
        )


def test_a_tenant_without_runs_gets_an_honest_writ(
    engine: Engine, data_dir: Path, tmp_path: Path
) -> None:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    tenant = Tenant(display_name="New Clinic (fictional)", primary_domain="new.example")
    session.add(tenant)
    session.commit()
    writ = export_writ(
        session,
        data_dir=data_dir,
        tenant=tenant,
        framework=get_framework(session, "nist-csf-2"),
        period=parse_period(*PERIOD, today=NOW.date()),
        include_raw=False,
        actor="tests",
        now=NOW,
    )
    members = _members(writ.data)
    statuses = {c["statusAtEnd"]["status"] for c in json.loads(members["controls.json"])}
    assert statuses == {"no_evidence"}
    assert b"no runs in the period" in members["summary.html"]
    assert verify_writ(_save(tmp_path, writ.data)).ok


# ------------------------------------------------------------------ API and CLI


def test_api_export_list_and_preview(client: TestClient, story: Session, tmp_path: Path) -> None:
    body = {"framework": "nist-csf-2", "periodFrom": PERIOD[0], "periodTo": PERIOD[1]}
    response = client.post("/api/writs", json=body)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert (
        'filename="writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip"'
        in (response.headers["content-disposition"])
    )
    assert verify_writ(_save(tmp_path, response.content)).ok

    listed = client.get("/api/writs").json()
    assert listed["tenant"]["primaryDomain"] == "harbourline.example"
    (row,) = listed["writs"]
    assert row["framework"] == "nist-csf-2" and row["actor"] == "owner via tests"
    assert row["ledgerSeq"] == int(response.headers["x-adjudicator-ledger-seq"])
    assert len(listed["keyId"]) == 16

    preview = client.get(
        "/api/writs/summary",
        params={"framework": "nist-csf-2", "from": "2026-09-01", "to": "2026-11-29"},
    )
    assert preview.status_code == 200
    assert preview.headers["content-security-policy"].startswith("default-src 'none'")
    assert "Preview." in preview.text and "<h1>NIST" in preview.text
    # Previewing records nothing.
    assert len(client.get("/api/writs").json()["writs"]) == 1


def test_api_errors_are_specific(client: TestClient, story: Session) -> None:
    bad = client.post(
        "/api/writs",
        json={"framework": "nist-csf-2", "periodFrom": "2026-11-02", "periodTo": "2026-11-01"},
    )
    assert bad.status_code == 422 and "starts after it ends" in bad.json()["detail"]
    missing = client.post(
        "/api/writs", json={"framework": "nope", "periodFrom": PERIOD[0], "periodTo": PERIOD[1]}
    )
    assert missing.status_code == 404
    no_client = TestClient(client.app, base_url="http://127.0.0.1")
    refused = no_client.post(
        "/api/writs",
        json={"framework": "nist-csf-2", "periodFrom": PERIOD[0], "periodTo": PERIOD[1]},
    )
    assert refused.status_code == 403


def test_cli_export_and_verify(
    story: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli_main(
        [
            "export",
            "writ",
            "--tenant",
            "harbourline.example",
            "--framework",
            "nist-csf-2",
            "--from",
            PERIOD[0],
            "--to",
            PERIOD[1],
            "--out",
            str(tmp_path),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    (path,) = tmp_path.glob("writ-*.zip")
    assert cli_main(["verify", str(path)]) == 0
    assert "Writ verified:" in capsys.readouterr().out
    assert cli_main(["ledger", "key"]) == 0
    assert capsys.readouterr().out.startswith("Key ID: ")


def test_seeding_the_ruling_is_idempotent(story: Session, data_dir: Path) -> None:
    assert demo.seed_rulings(story, data_dir, demo.FIXTURE_DIR) == 0


def test_writ_has_a_coverage_table(story: Session, data_dir: Path) -> None:
    exported = _export(story, data_dir)
    with zipfile.ZipFile(io.BytesIO(exported.data)) as z:
        controls = {c["ref"]: c for c in json.loads(z.read("controls.json"))}
        summary = z.read("summary.html").decode()
    mfa = controls["PR.AA-03"]
    assert mfa["coverage"]["summary"] == (
        "Satisfied on 0 of 90 days · Partial 42 · Failing 43 · Unknown 5"
    )
    assert len(mfa["dailyStatus"]) == 90
    assert mfa["dailyStatus"][59] == {"day": "2026-10-30", "status": "unknown"}
    # A control with no mapped checks has no measured coverage.
    assert controls["GV.OC-01"]["coverage"] is None
    assert controls["GV.OC-01"]["dailyStatus"] == []
    assert 'id="coverage"' in summary
    assert "Satisfied on 85 of 90 days · Unknown 5" in summary


def test_writ_carries_identity_analysis(story: Session, data_dir: Path, tmp_path: Path) -> None:
    """Workloads, paths to tier 0 and separation of duties, from the last snapshot of the period."""
    demo.seed_identity(story, data_dir)
    exported = _export(story, data_dir)
    files = _members(exported.data)
    for name in ("identity/workloads.json", "identity/tier0.json", "identity/sod.json"):
        assert name in files, name
    tier0 = json.loads(files["identity/tier0.json"])
    assert tier0["paths"] and all(p["sentence"] for p in tier0["paths"])
    sod = json.loads(files["identity/sod.json"])
    assert [r["id"] for r in sod["rules"]] == ["SOD-ENTRA-01", "SOD-ENTRA-02"]
    summary = files["summary.html"].decode("utf-8")
    assert 'id="tier0"' in summary and 'id="sod"' in summary
    assert verify_writ(_save(tmp_path, exported.data)).ok
    assert b"harbourline.example" not in files["identity/tier0.json"] + files["identity/sod.json"]
