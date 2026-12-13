"""Catalog sync, owner text, mapping decisions and the frameworks API."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from adjudicator import cli
from adjudicator.catalogs import load_bundle
from adjudicator.config import ROOT_DIR
from adjudicator.frameworks import (
    MappingProblem,
    OwnerTextProblem,
    add_owner_mapping,
    decide_mapping,
    import_owner_text,
    parse_owner_text,
    sync_catalogs,
)
from adjudicator.ledger import verify_database
from adjudicator.models import Check, Control, Framework, LedgerEntry, Mapping

BUNDLE = load_bundle(ROOT_DIR / "catalogs")


@pytest.fixture
def synced(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    return session


def _mapping(session: Session, check_ref: str, framework: str, control_ref: str) -> Mapping:
    mapping = session.scalar(
        select(Mapping)
        .join(Control)
        .join(Framework)
        .where(
            Mapping.check_ref == check_ref, Framework.key == framework, Control.ref == control_ref
        )
    )
    assert mapping is not None
    return mapping


def test_sync_loads_frameworks_controls_and_curated_mappings(synced: Session) -> None:
    assert synced.scalar(select(func.count()).select_from(Framework)) == 5
    assert synced.scalar(select(func.count()).select_from(Control)) == 144 + 109 + 93 + 106 + 61
    # 25 Maester + 109 ScubaGear → NIST, 109 ScubaGear → SCuBA, 144 Maester CIS → CIS,
    # 115 Prowler → CIS, 8 TCM → NIST CSF 2.0.
    assert (
        synced.scalar(select(func.count()).select_from(Mapping))
        == 25 + 109 + 109 + 144 + 115 + 8 + 12  # + built-in custom checks (v5)
    )
    statuses = set(synced.scalars(select(Mapping.status)))
    assert statuses == {"approved"}
    assert set(synced.scalars(select(Mapping.origin))) == {"curated"}
    mfa = _mapping(synced, "scuba:MS.AAD.3.2v2", "cisa-scuba", "MS.AAD.3.2v2")
    assert "directly" in mfa.rationale
    # Licensed frameworks never store text.
    iso = synced.scalars(
        select(Control).join(Framework).where(Framework.key == "iso-27001-2022")
    ).all()
    assert iso and all(c.text is None for c in iso)
    # Checks referenced before any import exist as placeholders with the right tool.
    check = synced.get(Check, "maester:CIS.M365.5.2.2.2")
    assert check is not None and check.tool == "maester"
    prowler_check = synced.get(Check, "prowler:entra_admin_users_cloud_only")
    assert prowler_check is not None and prowler_check.tool == "prowler"


def test_sync_is_ledgered_once_and_is_idempotent(synced: Session, data_dir: Path) -> None:
    entries = synced.scalars(select(LedgerEntry)).all()
    assert [e.entry_type for e in entries] == ["catalog.synced"]
    payload = entries[0].payload
    assert payload["fingerprint"] == BUNDLE.fingerprint
    assert {c["key"] for c in payload["catalogs"]} == {c.key for c in BUNDLE.catalogs}
    assert payload["changes"]["mappingsAdded"] == 387 + 115 + 8 + 12

    again = sync_catalogs(synced, BUNDLE, data_dir=data_dir)
    assert not again.changed and again.ledger_seq is None
    assert synced.scalar(select(func.count()).select_from(LedgerEntry)) == 1
    assert verify_database(synced, data_dir).ok


def test_sync_never_overrides_an_owner_decision(synced: Session, data_dir: Path) -> None:
    mapping = _mapping(synced, "maester:MT.1001", "nist-csf-2", "PR.AA-03")
    decide_mapping(
        synced, mapping.id, decision="reject", actor="owner via tests", data_dir=data_dir
    )
    sync_catalogs(synced, BUNDLE, data_dir=data_dir)
    synced.refresh(mapping)
    assert mapping.status == "rejected"


def test_decisions_are_ledgered_and_repeat_decisions_refused(
    synced: Session, data_dir: Path
) -> None:
    mapping = _mapping(synced, "maester:MT.1007", "nist-csf-2", "PR.AA-03")
    decide_mapping(
        synced,
        mapping.id,
        decision="reject",
        actor="owner via tests",
        data_dir=data_dir,
        note="Covered elsewhere",
    )
    assert mapping.status == "rejected" and mapping.decided_by == "owner via tests"
    with pytest.raises(MappingProblem, match="already rejected"):
        decide_mapping(synced, mapping.id, decision="reject", actor="x", data_dir=data_dir)
    decide_mapping(
        synced, mapping.id, decision="approve", actor="owner via tests", data_dir=data_dir
    )

    decided = synced.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.entry_type == "mapping.decided")
        .order_by(LedgerEntry.seq)
    ).all()
    assert [(e.payload["decision"], e.payload["previousStatus"]) for e in decided] == [
        ("reject", "approved"),
        ("approve", "rejected"),
    ]
    first = decided[0].payload
    assert first["checkRef"] == "maester:MT.1007" and first["controlRef"] == "PR.AA-03"
    assert first["noteSha256"] and "Covered elsewhere" not in json.dumps(first)
    assert verify_database(synced, data_dir).ok


def test_owner_mappings_need_a_rationale_a_known_check_and_no_duplicate(
    synced: Session, data_dir: Path
) -> None:
    common = {"actor": "owner via tests", "data_dir": data_dir, "framework_key": "nist-csf-2"}
    with pytest.raises(MappingProblem, match="why"):
        add_owner_mapping(
            synced, check_ref="maester:MT.1001", control_ref="DE.CM-03", rationale=" ", **common
        )
    with pytest.raises(MappingProblem, match="No check"):
        add_owner_mapping(
            synced, check_ref="maester:MT.9999", control_ref="DE.CM-03", rationale="r", **common
        )
    with pytest.raises(MappingProblem, match="already mapped"):
        add_owner_mapping(
            synced, check_ref="maester:MT.1001", control_ref="PR.AA-03", rationale="r", **common
        )
    mapping = add_owner_mapping(
        synced,
        check_ref="maester:MT.1001",
        control_ref="DE.CM-09",
        rationale="Device compliance shows endpoints are monitored.",
        **common,
    )
    assert (mapping.origin, mapping.status) == ("owner", "approved")
    last = synced.scalars(select(LedgerEntry).order_by(LedgerEntry.seq.desc())).first()
    assert last is not None and last.entry_type == "mapping.decided"
    assert last.payload["origin"] == "owner"


def test_owner_text_import_csv_and_json(synced: Session) -> None:
    rows = parse_owner_text(b"ref,text\n5.1,My licensed wording.\n9.99,Unknown\n", "iso.csv")
    report = import_owner_text(synced, "iso-27001-2022", rows)
    assert report.updated == 1 and report.unknown_refs == ("9.99",)
    control = synced.scalar(
        select(Control)
        .join(Framework)
        .where(Framework.key == "iso-27001-2022", Control.ref == "5.1")
    )
    assert control is not None
    assert control.owner_text == "My licensed wording." and control.text is None

    rows = parse_owner_text(json.dumps({"CC6.1": "Text"}).encode(), "soc2.json")
    assert import_owner_text(synced, "soc2-tsc-2017", rows).updated == 1

    with pytest.raises(OwnerTextProblem, match="already ships"):
        import_owner_text(synced, "nist-csf-2", {"PR.AA-01": "x"})
    with pytest.raises(OwnerTextProblem, match="No framework"):
        import_owner_text(synced, "nope", {"1": "x"})
    for raw, name, message in [
        (b"id,body\n1,x\n", "a.csv", "columns ref and text"),
        (b"[1, 2]", "a.json", "one object"),
        (b"\xff\xfe", "a.csv", "UTF-8"),
        (b"ref,text\n", "a.csv", "no rows"),
        (b"x", "a.txt", "Use a .csv"),
    ]:
        with pytest.raises(OwnerTextProblem, match=message):
            parse_owner_text(raw, name)


def test_cli_catalog_commands(
    engine: Engine, data_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["catalog", "validate"]) == 0
    assert "nist-csf-2" in capsys.readouterr().out
    assert cli.main(["catalog", "list"]) == 0
    assert "No frameworks loaded" in capsys.readouterr().out
    assert cli.main(["catalog", "sync"]) == 0
    assert "Catalogs synced" in capsys.readouterr().out
    assert cli.main(["catalog", "sync"]) == 0
    assert "up to date" in capsys.readouterr().out

    licensed = tmp_path / "my-iso.csv"
    licensed.write_text("ref,text\n5.1,SECRET LICENSED WORDING\n", encoding="utf-8")
    assert cli.main(["catalog", "import-text", "iso-27001-2022", str(licensed)]) == 0
    out = capsys.readouterr().out
    assert "Attached your text to 1 iso-27001-2022 controls" in out
    assert "SECRET LICENSED WORDING" not in out
    assert cli.main(["catalog", "import-text", "nist-csf-2", str(licensed)]) == 1
    assert "already ships" in capsys.readouterr().err
    assert cli.main(["catalog", "list"]) == 0
    assert "your text on 1" in capsys.readouterr().out


def test_cli_validate_fails_on_a_bad_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from adjudicator.config import get_settings

    bad = tmp_path / "catalogs"
    bad.mkdir()
    (bad / "x.yaml").write_text("schema: adjudicator.catalog/v1\nkey: x\n", encoding="utf-8")
    monkeypatch.setenv("ADJ_CATALOG_DIR", str(bad))
    get_settings.cache_clear()
    try:
        assert cli.main(["catalog", "validate"]) == 1
        assert "missing required field" in capsys.readouterr().err
    finally:
        get_settings.cache_clear()


# ------------------------------------------------------------------ API


@pytest.fixture
def api(client: TestClient, engine: Engine, data_dir: Path) -> TestClient:
    with Session(engine) as session:
        sync_catalogs(session, BUNDLE, data_dir=data_dir)
    return client


def test_frameworks_api_lists_and_describes(api: TestClient) -> None:
    frameworks = {f["key"]: f for f in api.get("/api/frameworks").json()}
    assert set(frameworks) == {c.key for c in BUNDLE.catalogs}
    nist = frameworks["nist-csf-2"]
    assert nist["textIncluded"] and nist["aiAvailable"] and nist["controlCount"] == 106
    assert nist["mappings"] == {"approved": 134 + 8 + 5, "pending": 0, "rejected": 0}
    assert not frameworks["iso-27001-2022"]["aiAvailable"]

    detail = api.get("/api/frameworks/nist-csf-2").json()
    refs = [c["ref"] for c in detail["controls"]]
    assert refs[0].startswith("GV.OC-01") and len(refs) == 106
    pr_aa_03 = next(c for c in detail["controls"] if c["ref"] == "PR.AA-03")
    assert pr_aa_03["textSource"] == "catalog"
    assert {m["checkRef"] for m in pr_aa_03["mappings"]} >= {
        "maester:MT.1007",
        "scuba:MS.AAD.3.2v2",
    }

    cis = api.get("/api/frameworks/cis-m365").json()
    assert all(c["text"] is None and c["textSource"] is None for c in cis["controls"])
    # Natural order: 2.1.9 before 2.1.10.
    cis_refs = [c["ref"] for c in cis["controls"]]
    assert cis_refs.index("2.1.9") < cis_refs.index("2.1.10")
    assert api.get("/api/frameworks/nope").status_code == 404


def test_mapping_decision_api(api: TestClient) -> None:
    rows = api.get("/api/mappings", params={"checkRef": "maester:MT.1007"}).json()
    assert [r["controlRef"] for r in rows] == ["PR.AA-03"]
    row = rows[0]
    response = api.post(f"/api/mappings/{row['id']}/decision", json={"decision": "reject"})
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["decidedBy"] == "owner via tests"
    again = api.post(f"/api/mappings/{row['id']}/decision", json={"decision": "reject"})
    assert again.status_code == 409 and "already rejected" in again.json()["detail"]
    missing = api.post(f"/api/mappings/{uuid.uuid4()}/decision", json={"decision": "approve"})
    assert missing.status_code == 404
    bad = api.post(f"/api/mappings/{row['id']}/decision", json={"decision": "maybe"})
    assert bad.status_code == 422
    ledger = api.get("/api/ledger", params={"entryType": "mapping.decided"}).json()
    assert ledger["entries"][0]["actor"] == "owner via tests"


def test_owner_mapping_api(api: TestClient) -> None:
    body = {
        "checkRef": "maester:MT.1001",
        "framework": "nist-csf-2",
        "controlRef": "DE.CM-09",
        "rationale": "Device compliance is monitored.",
    }
    created = api.post("/api/mappings", json=body)
    assert created.status_code == 201 and created.json()["origin"] == "owner"
    duplicate = api.post("/api/mappings", json=body)
    assert duplicate.status_code == 422 and "already mapped" in duplicate.json()["detail"]


def test_writes_need_the_client_header(api: TestClient) -> None:
    row = api.get("/api/mappings", params={"limit": 1}).json()[0]
    response = api.post(
        f"/api/mappings/{row['id']}/decision",
        json={"decision": "reject"},
        headers={"X-Adjudicator-Client": ""},
    )
    assert response.status_code == 403


def test_checks_api_searches(api: TestClient) -> None:
    rows = api.get("/api/checks", params={"q": "MS.AAD.3.2"}).json()
    assert [r["checkRef"] for r in rows] == ["scuba:MS.AAD.3.2v2"]
    assert rows[0]["tool"] == "scubagear" and rows[0]["approvedMappings"] == 2


def test_demo_seed_adds_labelled_example_suggestions(synced: Session, data_dir: Path) -> None:
    from adjudicator.demo import seed, seed_suggestions

    seed(synced, data_dir)
    created = seed_suggestions(synced)
    assert created >= 2
    pending = synced.scalars(select(Mapping).where(Mapping.status == "pending")).all()
    assert len(pending) == created
    for mapping in pending:
        assert mapping.origin == "ai_suggested"
        assert mapping.suggested_by == "fake:offline-keyword-match (demo)"
        assert mapping.citation_excerpt and mapping.citation_excerpt in (mapping.control.text or "")
    assert seed_suggestions(synced) == 0  # idempotent
    # Suggestions aren't decisions: the ledger has the sync, the tenant and the runs only.
    types = set(synced.scalars(select(LedgerEntry.entry_type)))
    assert types == {"catalog.synced", "tenant.created", "run.imported"}


def test_suggestion_requests_carry_no_tenant_data(synced: Session, data_dir: Path) -> None:
    from adjudicator.demo import DEMO_SUGGESTION_CHECKS, load_story, seed
    from adjudicator.mapping_suggestions import CheckSource, ControlSource, build_request

    seed(synced, data_dir)
    story = load_story()
    controls = [
        ControlSource(c.ref, c.text or "")
        for c in synced.scalars(
            select(Control).join(Framework).where(Framework.key == "cisa-scuba")
        )
    ]
    for ref in DEMO_SUGGESTION_CHECKS:
        check = synced.get(Check, ref)
        assert check is not None
        text = build_request(CheckSource(ref, check.title), "SCuBA", controls).input_text
        for secret in (
            story["tenant"]["display_name"],
            story["tenant"]["primary_domain"],
            story["tenant"]["tenant_guid"],
        ):
            assert secret not in text
