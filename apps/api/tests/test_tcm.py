"""Microsoft TCM: collector, parser and the durable drift record (v2 M3)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator.graph_client import GraphClient
from adjudicator.graph_replay import load_recording, replay_transport
from adjudicator.importer import import_run
from adjudicator.models import CheckResult, ConfigDrift, LedgerEntry, TcmMonitor
from adjudicator.parsers import ParseError, detect_tool, tcm
from adjudicator.tcm_collect import TcmPermissionError, collect
from adjudicator.tcm_store import baseline_fingerprint

ROOT = Path(__file__).resolve().parents[3]
TCM_DIR = ROOT / "fixtures" / "harbourline-tcm"
DAYS = (30, 32, 34, 52, 70, 88)
CA = "tcm:microsoft.entra.conditionalaccesspolicy"


def _raw(day: int) -> dict[str, Any]:
    return json.loads((TCM_DIR / f"tcm-day-{day:03d}.json").read_text(encoding="utf-8"))


def _bytes(day: int) -> bytes:
    return (TCM_DIR / f"tcm-day-{day:03d}.json").read_bytes()


@pytest.fixture
def session(engine: Engine) -> Session:
    return Session(engine, expire_on_commit=False)


# ------------------------------------------------------------------ collector


def test_collector_replays_the_recorded_graph_responses() -> None:
    recording = load_recording(TCM_DIR / "recording-day-032.json")
    misses: list[str] = []
    taken = datetime.fromisoformat(recording["takenAt"].replace("Z", "+00:00"))
    with GraphClient(
        lambda: "fictional-token", transport=replay_transport(recording, misses=misses)
    ) as client:
        raw = collect(
            client, tenant_guid="d5ffead2-0555-4abc-b5f0-734ccd124d13", clock=lambda: taken
        )
    assert misses == []
    assert raw == _raw(32)


def test_collector_only_sends_get_requests() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        return httpx.Response(200, json={"value": []})

    with GraphClient(lambda: "t", transport=httpx.MockTransport(handler)) as client:
        raw = collect(client, tenant_guid="d5ffead2-0555-4abc-b5f0-734ccd124d13")
    assert set(methods) == {"GET"}
    assert raw["monitors"] == [] and raw["missing"] == []


def test_missing_permission_names_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403, json={"error": {"code": "Authorization_RequestDenied", "message": "No."}}
        )

    with (
        GraphClient(lambda: "t", transport=httpx.MockTransport(handler)) as client,
        pytest.raises(TcmPermissionError, match=r"ConfigurationMonitoring\.Read\.All"),
    ):
        collect(client, tenant_guid="d5ffead2-0555-4abc-b5f0-734ccd124d13")


def test_a_failed_section_is_recorded_as_missing() -> None:
    recording = load_recording(TCM_DIR / "recording-day-032.json")
    for key in list(recording["responses"]):
        if "configurationDrifts" in key:
            recording["responses"][key] = {"status": 503, "body": {"error": {"code": "x"}}}
    with GraphClient(
        lambda: "t", transport=replay_transport(recording), sleep=lambda _s: None
    ) as client:
        raw = collect(client, tenant_guid="d5ffead2-0555-4abc-b5f0-734ccd124d13")
    assert [m["section"] for m in raw["missing"]] == ["drifts"]


# ------------------------------------------------------------------ parser


def test_parser_outcomes_follow_the_story() -> None:
    outcomes = {
        day: {r.check_ref: r.outcome for r in tcm.parse(_bytes(day)).results} for day in DAYS
    }
    assert outcomes[30][CA] == "pass"
    assert outcomes[32][CA] == "fail"
    assert outcomes[34][CA] == "pass"
    assert outcomes[52][CA] == "fail"
    assert outcomes[70][CA] == "pass"
    for day in DAYS:
        assert outcomes[day]["tcm:microsoft.exchange.accepteddomain"] == "pass"


def test_drift_details_name_property_and_values() -> None:
    result = next(r for r in tcm.parse(_bytes(32)).results if r.check_ref == CA)
    assert result.details.splitlines() == [
        "1 active drift reported by Microsoft TCM:",
        "Require MFA for all users: State is Disabled, expected Enabled.",
    ]
    assert result.attributes["activeDrifts"] == 1


def test_detected_and_tenant_read() -> None:
    assert detect_tool(_bytes(30)) == "tcm"
    run = tcm.parse(_bytes(30))
    assert run.tenant_guid == "d5ffead2-0555-4abc-b5f0-734ccd124d13"
    assert run.executed_at == datetime(2026, 9, 30, 6, 30, tzinfo=UTC)


def test_failed_monitor_run_is_an_error_not_a_pass() -> None:
    raw = _raw(30)
    for result in raw["monitoringResults"]:
        result["runStatus"] = "failed"
    outcomes = {r.check_ref: r.outcome for r in tcm.parse(json.dumps(raw).encode()).results}
    assert outcomes[CA] == "error"


def test_inactive_monitor_types_are_skipped_and_its_drifts_ignored() -> None:
    raw = _raw(32)
    for monitor in raw["monitors"]:
        monitor["status"] = "inactive"
    outcomes = {r.check_ref: r.outcome for r in tcm.parse(json.dumps(raw).encode()).results}
    assert set(outcomes.values()) == {"skipped"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema": "other"}, "isn't a TCM collection"),
        ({"tenantId": "not-a-guid"}, "no valid tenantId"),
        ({"monitors": "x"}, "monitors and drifts lists"),
        ({"monitors": [], "drifts": []}, "no monitors"),
    ],
)
def test_refusals(change: dict[str, Any], message: str) -> None:
    raw = _raw(30)
    raw.update(change)
    with pytest.raises(ParseError, match=message):
        tcm.parse(json.dumps(raw).encode())


def test_baseline_fingerprint_ignores_key_order() -> None:
    a = {"resources": [{"x": 1, "y": 2}], "parameters": []}
    b = {"parameters": [], "resources": [{"y": 2, "x": 1}]}
    assert baseline_fingerprint(a) == baseline_fingerprint(b)
    assert baseline_fingerprint(None) is None


# ------------------------------------------------------------------ durable record


def _import_story(session: Session, data_dir: Path, days: tuple[int, ...] = DAYS) -> None:
    for day in days:
        import_run(session, tool="tcm", data=_bytes(day), data_dir=data_dir)


def _ledger_types(session: Session) -> list[str]:
    return [
        e.entry_type
        for e in session.scalars(select(LedgerEntry).order_by(LedgerEntry.seq))
        if e.entry_type.startswith("tcm.")
    ]


def test_story_keeps_every_drift_after_microsoft_deletes_it(
    session: Session, data_dir: Path
) -> None:
    _import_story(session, data_dir)
    drifts = {d.resource_name_redacted: d for d in session.scalars(select(ConfigDrift))}
    mfa = drifts["Require MFA for all users"]
    # Microsoft deleted the fixed drift after 30 days (absent on day 88); it is still here.
    assert all(d["id"] != mfa.drift_uid for d in _raw(88)["drifts"])
    assert (mfa.status, mfa.first_seen_at.day, mfa.resolved_at.day) == ("fixed", 2, 4)  # type: ignore[union-attr]
    assert mfa.properties_redacted == [
        {"propertyName": "State", "currentValue": "Disabled", "desiredValue": "Enabled"}
    ]
    legacy = drifts["Block legacy authentication"]
    # The day-70 baseline change wiped Microsoft's drift without fixing it.
    assert legacy.status == "gone"
    assert _ledger_types(session) == [
        "tcm.drift_opened",
        "tcm.drift_resolved",
        "tcm.drift_opened",
        "tcm.baseline_changed",
        "tcm.drift_gone",
    ]
    gone = session.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == "tcm.drift_gone")
    ).one()
    assert gone.payload["reason"] == "the monitor's baseline changed"
    monitor = session.scalars(
        select(TcmMonitor).where(TcmMonitor.display_name == "Identity baseline")
    ).one()
    assert (
        monitor.baseline_changed_at is not None and monitor.baseline_changed_at.day == 9
    )  # Nov 9 = day 70
    # The history is signed: the whole chain, and every raw collection on disk, verify.
    from adjudicator.ledger import verify_database

    report = verify_database(session, data_dir)
    assert report.ok, report.message
    assert report.artifacts_checked == len(DAYS)
    opened = session.scalars(
        select(LedgerEntry).where(LedgerEntry.entry_type == "tcm.drift_opened")
    ).first()
    assert opened is not None and opened.signature and opened.payload["driftId"] == mfa.drift_uid


def test_check_results_are_stored_per_resource_type(session: Session, data_dir: Path) -> None:
    import_run(session, tool="tcm", data=_bytes(32), data_dir=data_dir)
    result = session.scalars(select(CheckResult).where(CheckResult.check_ref == CA)).one()
    assert result.outcome == "fail"
    assert "State is Disabled, expected Enabled" in result.details_redacted


def test_out_of_order_import_does_not_move_the_record_backwards(
    session: Session, data_dir: Path
) -> None:
    _import_story(session, data_dir, (30, 34))
    outcome = import_run(session, tool="tcm", data=_bytes(32), data_dir=data_dir)
    assert outcome.created
    mfa = session.scalars(select(ConfigDrift)).one()
    # Day 34 saw it already fixed; importing day 32 afterwards doesn't reopen it.
    assert mfa.status == "fixed"
    assert "tcm.drift_opened" not in _ledger_types(session)


def test_drift_values_are_redacted(session: Session, data_dir: Path) -> None:
    raw = _raw(32)
    raw["drifts"][0]["driftedProperties"] = [
        {
            "propertyName": "ExcludeUsers",
            "currentValue": "ceo@harbourline.example",
            "desiredValue": "",
        }
    ]
    raw["takenAt"] = "2026-10-02T07:00:00Z"
    import_run(session, tool="tcm", data=json.dumps(raw).encode(), data_dir=data_dir)
    row = session.scalars(select(ConfigDrift)).one()
    assert "ceo@" not in json.dumps(row.properties_redacted)
    result = session.scalars(select(CheckResult).where(CheckResult.check_ref == CA)).one()
    assert "ceo@" not in result.details_redacted


def test_drifts_not_collected_are_not_marked_gone(session: Session, data_dir: Path) -> None:
    import_run(session, tool="tcm", data=_bytes(32), data_dir=data_dir)
    raw = copy.deepcopy(_raw(34))
    raw["drifts"] = []
    raw["missing"] = [{"section": "drifts", "permission": "x", "reason": "Graph failed."}]
    import_run(session, tool="tcm", data=json.dumps(raw).encode(), data_dir=data_dir)
    assert session.scalars(select(ConfigDrift)).one().status == "active"


def test_cli_collect_tcm_imports_a_collection(
    engine: Engine,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from adjudicator import graph_auth, tcm_collect
    from adjudicator.cli import main
    from adjudicator.config import get_settings
    from adjudicator.database import get_session_factory
    from adjudicator.models import Tenant

    monkeypatch.delenv("ADJ_GRAPH_CLIENT_ID", raising=False)
    get_settings.cache_clear()
    assert main(["collect", "tcm"]) == 2
    assert "ADJ_GRAPH_CLIENT_ID" in capsys.readouterr().err

    with get_session_factory()() as s:
        s.add(
            Tenant(
                display_name="Harbourline Dental Group (fictional)",
                tenant_guid="d5ffead2-0555-4abc-b5f0-734ccd124d13",
                primary_domain="harbourline.example",
            )
        )
        s.commit()
    monkeypatch.setattr(graph_auth, "certificate_token_provider", lambda **_k: lambda: "t")
    monkeypatch.setattr(tcm_collect, "collect", lambda _client, **_k: _raw(32))
    saved = data_dir.parent / "raw.json"
    code = main(
        [
            "collect",
            "tcm",
            "--client-id",
            "fictional-app",
            "--certificate",
            "fictional.pem",
            "--save",
            str(saved),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Imported the Microsoft TCM run" in out
    assert json.loads(saved.read_text(encoding="utf-8")) == _raw(32)


# ------------------------------------------------------------------ demo and API


def test_demo_seed_and_drift_api(engine: Engine, data_dir: Path, client: TestClient) -> None:
    from adjudicator import demo
    from adjudicator.database import get_session_factory

    with get_session_factory()() as s:
        assert demo.seed_tcm(s, data_dir) == 6
        assert demo.seed_tcm(s, data_dir) == 0  # idempotent
    body = client.get("/api/tcm/drifts").json()
    assert body["tenant"]["displayName"].startswith("Harbourline")
    monitors = [m["displayName"] for m in body["monitors"]]
    assert monitors == ["Exchange baseline", "Identity baseline"]
    assert body["counts"] == {"active": 0, "fixed": 1, "gone": 1}
    assert [d["status"] for d in body["drifts"]] == ["gone", "fixed"]
    assert "@harbourline.example" not in json.dumps(body)
    active_only = client.get("/api/tcm/drifts", params={"status": "active"}).json()
    assert active_only["drifts"] == []


def test_drift_api_without_collections(engine: Engine, client: TestClient) -> None:
    body = client.get("/api/tcm/drifts").json()
    assert body["monitors"] == [] and body["drifts"] == []


def test_older_aad_spelling_is_normalised() -> None:
    assert tcm.resource_type("Microsoft.AAD.ConditionalAccessPolicy") == (
        "microsoft.entra.conditionalaccesspolicy"
    )
    assert (
        tcm.resource_type("microsoft.exchange.accepteddomain")
        == "microsoft.exchange.accepteddomain"
    )
