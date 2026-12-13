"""Evidence request lists (v3 M6): import, suggestions, decisions, statuses, export."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs
from adjudicator.ledger import verify_database
from adjudicator.models import EvidenceItem, LedgerEntry, RequestLink, Tenant
from adjudicator.request_lists import (
    LinkView,
    RequestProblem,
    add_link,
    answer,
    decide_link,
    export,
    import_list,
    parse_list,
    request_status,
)

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "fixtures/harbourline-requests/sample-request-list.csv"
BUNDLE = load_bundle(get_settings().catalog_dir)
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


@pytest.fixture
def story(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_identity(session, data_dir)
    demo.seed_access_review(session, data_dir)  # attaches the completed review as a document
    return session


def _tenant(session: Session) -> Tenant:
    return session.scalars(select(Tenant).where(Tenant.is_demo.is_(True))).one()


def _import(session: Session, data_dir: Path, framework: str | None = None):  # type: ignore[no-untyped-def]
    return import_list(
        session,
        tenant=_tenant(session),
        title="Quarterly IT controls review (fictional)",
        data=SAMPLE.read_bytes(),
        filename=SAMPLE.name,
        actor="tests",
        data_dir=data_dir,
        auditor="Jordan Pike <jordan.pike@marlowe.example>",
        framework_key=framework,
    )


# ------------------------------------------------------------------ parsing


def test_parse_finds_the_header_below_a_preamble() -> None:
    parsed = parse_list(SAMPLE.read_bytes(), SAMPLE.name)
    assert [r.ref for r in parsed] == [f"REQ-0{i}" for i in range(1, 7)]
    assert parsed[0].hint == "PR.AA-03" and parsed[0].due.isoformat() == "2026-12-15"  # type: ignore[union-attr]
    assert parsed[3].hint is None


def _csv(rows: list[list[str]]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue().encode()


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([["ID", "Thing"], ["1", "x"]], "No header row"),
        ([["Request"]], "no requests"),
        ([["ID", "Request"], ["A", "x"], ["A", "y"]], "unique: A"),
        ([["Request", "Due"], ["x", "next week"]], "isn't a date"),
    ],
)
def test_parse_problems_are_specific(rows: list[list[str]], message: str) -> None:
    with pytest.raises(RequestProblem, match=message):
        parse_list(_csv(rows), "list.csv")


def test_parse_reads_xlsx_and_excel_dates() -> None:
    from adjudicator.review_sheets import write_table_xlsx

    data = write_table_xlsx(
        [["Ref", "Description", "Due"], ["R1", "Show PR.AA-03", "46371"]],
        sheet="Requests",
        widths=(10, 40, 10),
        about=[["x"]],
    )
    (parsed,) = parse_list(data, "list.xlsx")
    assert parsed.ref == "R1" and parsed.due is not None and parsed.due.isoformat() == "2026-12-15"
    with pytest.raises(RequestProblem, match=r"as \.xlsx or \.csv"):
        parse_list(data, "list.pdf")


# ------------------------------------------------------------------ statuses


def _link(status: str, has: bool, label: str = "x") -> LinkView:
    return LinkView("1", "control", "owner", status, "", label, "", has)


def test_status_rules() -> None:
    assert request_status([])[0] == "missing"
    assert "waiting for review" in request_status([_link("pending", True)])[1]
    assert request_status([_link("approved", False)])[0] == "missing"
    assert request_status([_link("approved", True), _link("rejected", False)])[0] == "provided"
    status, reason = request_status([_link("approved", True), _link("approved", False, "PR.X")])
    assert status == "partial" and "PR.X" in reason


# ------------------------------------------------------------------ the story


def test_import_suggests_redacts_and_ledgers(story: Session, data_dir: Path) -> None:
    request_list = _import(story, data_dir)
    requests = {r.ref: r for r in request_list.requests}
    # The email in REQ-06 and the auditor's are redacted before storage.
    assert "harbourline.example" not in requests["REQ-06"].text_redacted
    assert request_list.auditor_redacted and "marlowe.example" not in request_list.auditor_redacted
    suggested = {
        (r.ref, link.control.ref) for r in request_list.requests for link in r.links if link.control
    }
    assert ("REQ-01", "PR.AA-03") in suggested and ("REQ-03", "MS.AAD.1.1v1") in suggested
    # The access review document matches REQ-04 by its title.
    docs = [link for link in requests["REQ-04"].links if link.evidence_id]
    assert docs and all(link.status == "pending" for link in docs)
    # Suggestions don't count until a person approves them.
    view = answer(story, request_list, NOW)
    assert {r.status for r in view.requests} == {"missing"}
    entry = story.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == "requests.imported")
    ).one()
    assert entry.payload["requests"] == 6 and entry.tenant_id == _tenant(story).id
    assert verify_database(story, data_dir).ok


def test_decisions_make_requests_provided_partial_missing(story: Session, data_dir: Path) -> None:
    request_list = _import(story, data_dir, framework="nist-csf-2")
    tenant = _tenant(story)
    requests = {r.ref: r for r in request_list.requests}
    for link in requests["REQ-01"].links:
        decide_link(
            story, link.id, tenant=tenant, decision="approve", actor="owner", data_dir=data_dir
        )
    view = {r.ref: r for r in answer(story, request_list, NOW).requests}
    pr_aa_03 = next(link for link in view["REQ-01"].links if link.control_ref == "PR.AA-03")
    assert pr_aa_03.control_status != "no_evidence"
    assert view["REQ-01"].status == "provided"
    # Link a control with no evidence as well: partial.
    add_link(
        story,
        requests["REQ-01"].id,
        tenant=tenant,
        actor="owner",
        data_dir=data_dir,
        framework_key="nist-csf-2",
        control_ref="GV.OC-01",
    )
    view = {r.ref: r for r in answer(story, request_list, NOW).requests}
    assert view["REQ-01"].status == "partial" and "GV.OC-01" in view["REQ-01"].reason
    # A rejected suggestion never counts.
    for link in requests["REQ-04"].links:
        decide_link(
            story, link.id, tenant=tenant, decision="reject", actor="owner", data_dir=data_dir
        )
    view = {r.ref: r for r in answer(story, request_list, NOW).requests}
    assert view["REQ-04"].status == "missing"
    # A document linked by the owner provides evidence.
    document = story.scalars(
        select(EvidenceItem).where(
            EvidenceItem.tenant_id == tenant.id, EvidenceItem.artifact_sha256.is_not(None)
        )
    ).first()
    assert document is not None
    with pytest.raises(RequestProblem, match="already linked"):
        add_link(
            story,
            requests["REQ-04"].id,
            tenant=tenant,
            actor="owner",
            data_dir=data_dir,
            evidence_id=document.id,
        )
    decide_link(
        story,
        requests["REQ-04"].links[0].id,
        tenant=tenant,
        decision="approve",
        actor="owner",
        data_dir=data_dir,
    )
    view = {r.ref: r for r in answer(story, request_list, NOW).requests}
    assert view["REQ-04"].status == "provided"
    with pytest.raises(RequestProblem, match="already approved"):
        decide_link(
            story,
            requests["REQ-04"].links[0].id,
            tenant=tenant,
            decision="approve",
            actor="owner",
            data_dir=data_dir,
        )
    decisions = story.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == "request.decided")
    ).all()
    assert len(decisions) >= 4
    assert verify_database(story, data_dir).ok


def test_export_csv_and_xlsx(story: Session, data_dir: Path) -> None:
    request_list = _import(story, data_dir)
    view = answer(story, request_list, NOW)
    text = export(view, "csv").decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0][:3] == ["Request ID", "Request", "Status"] and len(rows) == 7
    assert {row[2] for row in rows[1:]} == {"Missing"}
    data = export(view, "xlsx")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "xl/worksheets/sheet1.xml" in archive.namelist()
    # The exported workbook reads back as a request list.
    assert [r.ref for r in parse_list(data, "answered.xlsx")] == [f"REQ-0{i}" for i in range(1, 7)]


def test_other_tenants_cannot_touch_a_list(story: Session, data_dir: Path) -> None:
    request_list = _import(story, data_dir)
    other = Tenant(display_name="Other (fictional)", primary_domain="other.example")
    story.add(other)
    story.commit()
    link = story.scalars(select(RequestLink)).first()
    assert link is not None
    with pytest.raises(LookupError):
        decide_link(story, link.id, tenant=other, decision="approve", actor="x", data_dir=data_dir)
    with pytest.raises(LookupError):
        add_link(
            story,
            request_list.requests[0].id,
            tenant=other,
            actor="x",
            data_dir=data_dir,
            framework_key="nist-csf-2",
            control_ref="PR.AA-01",
        )


# ------------------------------------------------------------------ API, CLI and writs


def test_api_round_trip(client: object, story: Session, data_dir: Path) -> None:
    from fastapi.testclient import TestClient

    assert isinstance(client, TestClient)
    tenant = _tenant(story)
    created = client.post(
        "/api/requests",
        data={
            "title": "API list (fictional)",
            "framework": "nist-csf-2",
            "tenantId": str(tenant.id),
        },
        files={"file": ("list.csv", SAMPLE.read_bytes(), "text/csv")},
    )
    assert created.status_code == 201, created.text
    detail = created.json()
    assert detail["counts"] == {"provided": 0, "partial": 0, "missing": 6}
    req = next(r for r in detail["requests"] if r["ref"] == "REQ-01")
    link = next(link for link in req["links"] if link["controlRef"] == "PR.AA-03")
    decided = client.post(
        f"/api/requests/{detail['id']}/links/{link['id']}/decision", json={"decision": "approve"}
    )
    assert decided.status_code == 200
    req_after = next(r for r in decided.json()["requests"] if r["ref"] == "REQ-01")
    assert next(x for x in req_after["links"] if x["id"] == link["id"])["status"] == "approved"
    # At the demo's "now" the evidence is current, so the request is provided. (Today it
    # may have gone stale, which is the point of computing it at a moment.)
    at_demo = client.get(f"/api/requests/{detail['id']}", params={"at": NOW.isoformat()}).json()
    assert next(r for r in at_demo["requests"] if r["ref"] == "REQ-01")["status"] == "provided"
    again = client.post(
        f"/api/requests/{detail['id']}/links/{link['id']}/decision", json={"decision": "approve"}
    )
    assert again.status_code == 409
    added = client.post(
        f"/api/requests/{detail['id']}/requests/{req['id']}/links",
        json={"framework": "nist-csf-2", "controlRef": "NOPE"},
    )
    assert added.status_code == 422 and "no control" in added.json()["detail"]
    index = client.get("/api/requests", params={"tenantId": str(tenant.id)}).json()
    assert index["lists"][0]["requests"] == 6
    xlsx = client.get(f"/api/requests/{detail['id']}/export")
    assert xlsx.status_code == 200 and xlsx.content.startswith(b"PK")
    csv_out = client.get(f"/api/requests/{detail['id']}/export", params={"format": "csv"})
    assert csv_out.text.lstrip("\ufeff").startswith("Request ID,Request,Status")
    bad = client.post(
        "/api/requests",
        data={"title": "x"},
        files={"file": ("list.pdf", b"%PDF", "application/pdf")},
    )
    assert bad.status_code == 422
    assert client.get(f"/api/requests/{uuid4()}").status_code == 404


def uuid4() -> str:
    import uuid

    return str(uuid.uuid4())


def test_cli(
    story: Session, data_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.cli import main as cli_main

    assert (
        cli_main(
            [
                "requests",
                "import",
                str(SAMPLE),
                "--title",
                "CLI list (fictional)",
                "--framework",
                "nist-csf-2",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    list_id = out.split("(list ")[1].split(")")[0]
    assert cli_main(["requests", "show", list_id]) == 0
    assert "0 provided, 0 partial, 6 missing" in capsys.readouterr().out
    target = tmp_path / "answered.csv"
    assert cli_main(["requests", "export", list_id, "--format", "csv", "--out", str(target)]) == 0
    assert target.read_bytes().startswith("﻿".encode())


def test_answered_lists_travel_in_the_writ(story: Session, data_dir: Path, tmp_path: Path) -> None:
    from adjudicator.dockets import get_framework
    from adjudicator.writ import export_writ, parse_period
    from adjudicator.writ_verify import verify_writ

    request_list = _import(story, data_dir)
    # The list arrives after the period (as audit lists do) and is still included,
    # answered as of the period's end.
    writ = export_writ(
        story,
        data_dir=data_dir,
        tenant=_tenant(story),
        framework=get_framework(story, "nist-csf-2"),
        period=parse_period("2026-09-01", "2026-11-29", today=NOW.date()),
        include_raw=False,
        actor="tests",
        now=NOW,
    )
    with zipfile.ZipFile(io.BytesIO(writ.data)) as archive:
        names = set(archive.namelist())
        index = __import__("json").loads(archive.read("requests.json"))
        summary = archive.read("summary.html").decode()
    assert index[0]["listId"] == str(request_list.id)
    assert index[0]["path"] in names and index[0]["counts"]["missing"] == 6
    assert "Evidence requests" in summary
    path = tmp_path / "w.zip"
    path.write_bytes(writ.data)
    assert verify_writ(path).ok


def test_demo_seed_finds_a_tenant_created_by_an_upload(story: Session, data_dir: Path) -> None:
    """In CI an upload creates the tenant before the demo seed runs, so it isn't flagged
    as the demo tenant; the seed must still find it (by GUID, like the other seeds)."""
    tenant = _tenant(story)
    tenant.is_demo = False
    story.commit()
    assert demo.seed_requests(story, data_dir) == 1
    assert demo.seed_requests(story, data_dir) == 0  # idempotent
