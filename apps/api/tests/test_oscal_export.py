"""OSCAL Assessment Results and POA&M export (v3 M4): valid against the official
OSCAL 1.2.3 schemas, faithful to the writ, never claiming more than the evidence."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from oscal_schema import errors
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo, oscal_export
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.dockets import get_framework
from adjudicator.frameworks import sync_catalogs
from adjudicator.models import Tenant
from adjudicator.provenance import sha256_bytes
from adjudicator.writ import collect, export_writ, parse_period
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


def _writ(
    session: Session,
    data_dir: Path,
    framework: str = "nist-csf-2",
    period: tuple[str, str] = PERIOD,
) -> dict[str, bytes]:
    data = export_writ(
        session,
        data_dir=data_dir,
        tenant=_tenant(session),
        framework=get_framework(session, framework),
        period=parse_period(*period, today=NOW.date()),
        include_raw=False,
        actor="owner via tests",
        now=NOW,
    ).data
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _all(values: Any, key: str) -> list[Any]:
    found: list[Any] = []
    if isinstance(values, dict):
        for k, v in values.items():
            if k == key:
                found.append(v)
            found += _all(v, key)
    elif isinstance(values, list):
        for v in values:
            found += _all(v, key)
    return found


@pytest.mark.parametrize("framework", ["nist-csf-2", "cisa-scuba", "cis-m365"])
def test_exports_validate_against_the_official_schemas(
    story: Session, data_dir: Path, framework: str
) -> None:
    members = _writ(story, data_dir, framework)
    ar = json.loads(members[oscal_export.AR_PATH])
    assert errors("assessment-results", ar) == []
    if oscal_export.POAM_PATH in members:
        assert errors("poam", json.loads(members[oscal_export.POAM_PATH])) == []
    # Never an empty array (OSCAL's minItems 1 everywhere) and never a score.
    assert not [v for v in _all(ar, "props") if v == []]
    assert "%" not in members[oscal_export.AR_PATH].decode()


def test_the_validator_catches_a_broken_document() -> None:
    assert errors("assessment-results", {"assessment-results": {"uuid": "nope"}})
    assert errors("poam", {"plan-of-action-and-milestones": {}})


def test_findings_match_the_writ(story: Session, data_dir: Path) -> None:
    members = _writ(story, data_dir)
    controls = {c["ref"]: c for c in json.loads(members["controls.json"])}
    result = json.loads(members[oscal_export.AR_PATH])["assessment-results"]["results"][0]
    findings = {f["target"]["target-id"]: f for f in result["findings"]}
    assert set(findings) == {oscal_export.control_id(ref) for ref in controls}
    for ref, control in controls.items():
        target = findings[oscal_export.control_id(ref)]["target"]
        end = control["statusAtEnd"]
        props = {p["name"]: p["value"] for p in target["props"]}
        assert props["status"] == end["status"]
        assert target["status"] == oscal_export.objective_status(end["status"], end["stale"])
        if target["status"]["state"] == "satisfied":
            assert end["status"] == "satisfied" and not end["stale"]


def test_status_mapping_never_overclaims() -> None:
    for status in ("partial", "failing", "conflicting", "no_evidence", "excepted"):
        for stale in (False, True):
            assert oscal_export.objective_status(status, stale)["state"] == "not-satisfied"
    assert oscal_export.objective_status("satisfied", True)["state"] == "not-satisfied"
    assert oscal_export.objective_status("satisfied", False) == {
        "state": "satisfied",
        "reason": "pass",
    }
    assert oscal_export.objective_status("failing", False)["reason"] == "fail"
    assert oscal_export.objective_status("no_evidence", False)["reason"] == "other"


def test_evidence_hashes_match_the_writ_files(story: Session, data_dir: Path) -> None:
    members = _writ(story, data_dir)
    ar = json.loads(members[oscal_export.AR_PATH])["assessment-results"]
    resources = ar["back-matter"]["resources"]
    linked = [r for r in resources if "rlinks" in r]
    assert linked
    for resource in linked:
        link = resource["rlinks"][0]
        assert link["hashes"][0]["value"] == sha256_bytes(members[link["href"]]), link["href"]
    # Every relevant-evidence and import-ap reference resolves to a resource.
    uuids = {r["uuid"] for r in resources}
    refs = [e["href"] for e in _all(ar, "relevant-evidence") for e in e]
    assert all(h.startswith("#") and h[1:] in uuids for h in [*refs, ar["import-ap"]["href"]])
    # And every related observation exists.
    observed = {o["uuid"] for o in ar["results"][0]["observations"]}
    related = [
        r["observation-uuid"]
        for f in ar["results"][0]["findings"]
        for r in f.get("related-observations", [])
    ]
    assert related and set(related) <= observed


def test_poam_lists_open_items_and_the_exception(story: Session, data_dir: Path) -> None:
    # The demo's exception (SCuBA MS.AAD.1.1v1) runs 22 Oct to 21 Nov.
    members = _writ(story, data_dir, "cisa-scuba", ("2026-09-01", "2026-11-15"))
    assert errors("poam", json.loads(members[oscal_export.POAM_PATH])) == []
    controls = {c["ref"]: c for c in json.loads(members["controls.json"])}
    plan = json.loads(members[oscal_export.POAM_PATH])["plan-of-action-and-milestones"]
    items = {i["props"][0]["value"] for i in plan["poam-items"]}
    open_refs = {
        r for r, c in controls.items() if c["statusAtEnd"]["status"] in oscal_export.OPEN_STATUSES
    }
    assert open_refs <= items
    risks = {r["title"].split(" ")[0]: r for r in plan["risks"]}
    excepted = [r for r in plan["risks"] if r["status"] == "deviation-approved"]
    (exception,) = [
        e for e in json.loads(members["exceptions.json"]) if e["stateAtEnd"] == "active"
    ]
    assert [r["deadline"] for r in excepted] == [exception["expiresAt"]]
    assert risks[exception["controlRef"]]["status"] == "deviation-approved"
    assert all(r["status"] == "open" for r in plan["risks"] if r not in excepted)


def test_oscal_files_are_signed_with_the_writ(
    story: Session, data_dir: Path, tmp_path: Path
) -> None:
    data = export_writ(
        story,
        data_dir=data_dir,
        tenant=_tenant(story),
        framework=get_framework(story, "nist-csf-2"),
        period=parse_period(*PERIOD, today=NOW.date()),
        include_raw=False,
        actor="tests",
        now=NOW,
    )
    listed = {f["path"] for f in data.manifest["files"]}
    assert {oscal_export.AR_PATH, oscal_export.POAM_PATH} <= listed
    path = tmp_path / "w.zip"
    path.write_bytes(data.data)
    assert verify_writ(path).ok


def test_no_poam_when_nothing_is_open(story: Session, data_dir: Path) -> None:
    content = collect(
        story,
        data_dir=data_dir,
        tenant=_tenant(story),
        framework=get_framework(story, "nist-csf-2"),
        period=parse_period(*PERIOD, today=NOW.date()),
        now=NOW,
    )
    from dataclasses import replace

    for control in content.controls:
        control.end = replace(control.end, status="satisfied", stale=False)
        control.exception_ids.clear()
    assert oscal_export.poam(content) is None


@pytest.mark.parametrize(
    ("ref", "token"),
    [("PR.AA-03", "PR.AA-03"), ("1.1.1", "ctl-1.1.1"), ("MS.AAD.1.1v1", "MS.AAD.1.1v1")],
)
def test_control_ids_are_oscal_tokens(ref: str, token: str) -> None:
    assert oscal_export.control_id(ref) == token


def test_a_lapsed_exception_is_not_an_approved_deviation(story: Session, data_dir: Path) -> None:
    members = _writ(story, data_dir, "cisa-scuba")
    plan = json.loads(members[oscal_export.POAM_PATH])["plan-of-action-and-milestones"]
    assert all(r["status"] == "open" for r in plan["risks"])


def test_api_and_cli_export(
    client: Any, story: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main as cli_main

    params = {"framework": "nist-csf-2", "from": PERIOD[0], "to": PERIOD[1]}
    got = client.get("/api/writs/oscal", params=params)
    assert got.status_code == 200, got.text
    assert "attachment" in got.headers["content-disposition"]
    assert errors("assessment-results", got.json()) == []
    plan = client.get("/api/writs/oscal", params={**params, "kind": "poam"})
    assert plan.status_code == 200 and errors("poam", plan.json()) == []
    assert client.get("/api/writs/oscal", params={**params, "kind": "ssp"}).status_code == 422

    code = cli_main(
        [
            "export",
            "oscal",
            "--framework",
            "nist-csf-2",
            "--from",
            PERIOD[0],
            "--to",
            PERIOD[1],
            "--kind",
            "poam",
            "--out",
            str(tmp_path),
        ]
    )
    assert code == 0
    (written,) = tmp_path.glob("oscal-poam-*.json")
    assert errors("poam", json.loads(written.read_text())) == []
    assert "unsigned" in capsys.readouterr().out


def test_the_published_samples_validate() -> None:
    samples = Path(__file__).resolve().parents[3] / "docs/sample-writ"
    ar = json.loads((samples / "oscal-assessment-results.json").read_text(encoding="utf-8"))
    plan = json.loads((samples / "oscal-poam.json").read_text(encoding="utf-8"))
    assert errors("assessment-results", ar) == []
    assert errors("poam", plan) == []
