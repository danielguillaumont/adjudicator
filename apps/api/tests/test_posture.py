"""Authentication methods and Microsoft Secure Score (v5 M2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from adjudicator import demo, posture_store
from adjudicator.graph_client import GraphClient
from adjudicator.graph_replay import replay_transport
from adjudicator.posture import (
    diff_methods,
    method_record,
    normalise_methods,
    normalise_score,
    render_method,
    score_changes,
    score_text,
)
from adjudicator.posture_collect import (
    AUTH_METHODS_PATH,
    SECURE_SCORE_PATH,
    PosturePermissionError,
    collect_auth_methods,
    collect_secure_scores,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "fixtures" / "harbourline-posture"
TENANT = "d5ffead2-0555-4abc-b5f0-734ccd124d13"


def raw(name: str) -> dict[str, Any]:
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


def resolve(kind: str, value: str) -> str:
    return f"{kind} {value[:8]}"


def methods(name: str) -> dict[str, Any]:
    return normalise_methods(raw(name)["policy"], resolve)


def test_methods_render_in_plain_english() -> None:
    rendered = [render_method(m) for m in methods("auth-methods-day-030.json")["methods"]]
    assert rendered == [
        "Microsoft Authenticator: on for all users.",
        "Passkeys (FIDO2): on for group 4c67da06.",
        "SMS: on for all users except group 65e471e0.",
        "Temporary Access Pass: on for group 4c67da06.",
        "Voice call: off.",
    ]
    unknown = normalise_methods(
        {"authenticationMethodConfigurations": [{"id": "Email", "state": "enabled"}]}, resolve
    )["methods"][0]
    assert render_method(unknown) == "Email one-time passcode: enabled (who for isn't reported)."
    assert "all_users" not in method_record(unknown)  # unknown stays unknown for checks


def test_method_diff() -> None:
    lines = diff_methods(methods("auth-methods-day-030.json"), methods("auth-methods-day-061.json"))
    assert lines == [
        "Passkeys (FIDO2): now includes all users",
        "Passkeys (FIDO2): no longer includes group 4c67da06",
        "SMS: on → off",
    ]


def test_scores_are_microsofts_numbers_exactly() -> None:
    day = normalise_score(
        {
            "createdDateTime": "2026-11-29T00:00:00Z",
            "currentScore": 405.25,
            "maxScore": 612.0,
            "controlScores": [{"controlName": "OneAdmin", "score": 1.0}],
        }
    )
    assert day == {
        "day": "2026-11-29",
        "current": "405.25",
        "max": "612",
        "activeUsers": None,
        "controls": [{"name": "OneAdmin", "category": "", "score": "1"}],
    }
    assert score_text("405.25", "612") == "Microsoft Secure Score: 405.25 of 612 points"
    assert "%" not in score_text("405.25", "612")
    assert normalise_score({"createdDateTime": "2026-11-29T00:00:00Z", "currentScore": "x"}) is None


def test_collectors_are_read_only_and_name_their_permissions() -> None:
    recording = {
        "responses": {
            "/v1.0" + AUTH_METHODS_PATH: {
                "status": 200,
                "body": raw("auth-methods-day-030.json")["policy"],
            },
            "/v1.0" + SECURE_SCORE_PATH: {
                "status": 200,
                "body": {"value": raw("securescore-day-030.json")["scores"]},
            },
        }
    }
    at = datetime(2026, 9, 30, 5, 40, tzinfo=UTC)
    with GraphClient(
        lambda: "x", transport=replay_transport(recording), sleep=lambda _s: None
    ) as client:
        auth = collect_auth_methods(client, tenant_guid=TENANT, clock=lambda: at)
        scores = collect_secure_scores(client, tenant_guid=TENANT, clock=lambda: at)
    assert len(auth["policy"]["authenticationMethodConfigurations"]) == 5
    assert len(scores["scores"]) == 90
    refused = {
        "responses": {
            k: {"status": 403, "body": {"error": {"code": "Forbidden"}}}
            for k in recording["responses"]
        }
    }
    with GraphClient(
        lambda: "x", transport=replay_transport(refused), sleep=lambda _s: None
    ) as client:
        with pytest.raises(PosturePermissionError, match=r"Policy\.Read\.AuthenticationMethod"):
            collect_auth_methods(client, tenant_guid=TENANT)
        with pytest.raises(PosturePermissionError, match=r"SecurityEvents\.Read\.All"):
            collect_secure_scores(client, tenant_guid=TENANT)


def _demo(engine: Engine, data_dir: Path) -> tuple[Session, Any]:
    from adjudicator.models import Tenant

    session = Session(engine)
    demo.seed_identity(session, data_dir)
    demo.seed_posture(session, data_dir)
    return session, session.query(Tenant).filter_by(is_demo=True).one()


def test_history_outlives_microsofts_90_days_and_never_changes(
    engine: Engine, data_dir: Path
) -> None:
    from adjudicator.models import LedgerEntry

    session, tenant = _demo(engine, data_dir)
    days = posture_store.score_days(session, tenant)
    assert (len(days), days[0].day, days[-1].day) == (150, "2026-07-03", "2026-11-29")
    # Re-reporting a kept day with a different number changes nothing.
    again = raw("securescore-day-090.json")
    again["scores"][0]["currentScore"] = 1.0
    assert (
        posture_store.record_scores(session, tenant=tenant, raw=again, data_dir=data_dir, actor="t")
        == 0
    )
    assert posture_store.score_days(session, tenant)[-1].current_score == "405.25"
    types = [e.entry_type for e in session.scalars(select(LedgerEntry))]
    assert types.count("secure_score.recorded") == 2 and types.count("auth_methods.snapshot") == 2
    lines = score_changes([posture_store.day_view(d) for d in days])
    assert "2026-10-01: 395.25 → 385.25 points (AdminMFAV2 10 → 0)" in lines


def test_api_and_the_weak_methods_check(client: object, engine: Engine, data_dir: Path) -> None:
    from fastapi.testclient import TestClient

    from adjudicator.campaigns import latest_snapshot
    from adjudicator.checks import load_checks
    from adjudicator.checks_store import run_checks

    assert isinstance(client, TestClient)
    session, tenant = _demo(engine, data_dir)
    body = client.get("/api/posture").json()
    assert body["score"] == "Microsoft Secure Score: 405.25 of 612 points"
    assert len(body["days"]) == 150
    assert body["methodChanges"][0]["lines"][-1] == "SMS: on → off"
    assert body["scoreChanges"][0].startswith("2026-11-12")
    [result] = run_checks(
        session,
        latest_snapshot(session, tenant),  # type: ignore[arg-type]
        tenant,
        [c for c in load_checks([ROOT / "catalogs" / "checks"]) if c.id == "CHK-AM-01"],
        data_dir,
    )
    assert result.outcome == "pass"  # SMS was switched off on 30 October


def test_writ_carries_methods_and_scores(engine: Engine, data_dir: Path) -> None:
    import io
    import zipfile

    from adjudicator.catalogs import load_bundle
    from adjudicator.config import get_settings
    from adjudicator.dockets import get_framework
    from adjudicator.frameworks import sync_catalogs
    from adjudicator.writ import export_writ, parse_period

    session, tenant = _demo(engine, data_dir)
    sync_catalogs(session, load_bundle(get_settings().catalog_dir), data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    exported = export_writ(
        session,
        data_dir=data_dir,
        tenant=tenant,
        framework=get_framework(session, "nist-csf-2"),
        period=parse_period("2026-09-01", "2026-11-29", today=datetime(2026, 11, 30).date()),
        include_raw=False,
        actor="tests",
        now=datetime(2026, 11, 30, 12, tzinfo=UTC),
    )
    with zipfile.ZipFile(io.BytesIO(exported.data)) as archive:
        posture = json.loads(archive.read("configuration/authentication-and-secure-score.json"))
        summary = archive.read("summary.html").decode("utf-8")
    assert len(posture["secureScore"]["days"]) == 90  # 1 Sep to 29 Nov
    assert posture["authenticationMethods"]["changes"][0]["lines"][-1] == "SMS: on → off"
    assert 'id="posture"' in summary and "not an Adjudicator status" in summary
