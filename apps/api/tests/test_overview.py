"""Overview and run diffs against the fictional story (Phase 6)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from adjudicator import demo
from adjudicator.catalogs import load_bundle
from adjudicator.config import get_settings
from adjudicator.frameworks import sync_catalogs

BUNDLE = load_bundle(get_settings().catalog_dir)


@pytest.fixture
def story(engine: Engine, data_dir: Path) -> Session:
    session = Session(engine)
    sync_catalogs(session, BUNDLE, data_dir=data_dir)
    demo.seed(session, data_dir, demo.FIXTURE_DIR)
    demo.seed_exceptions(session, data_dir, demo.FIXTURE_DIR)
    return session


def test_overview_without_data_is_empty_not_an_error(client: TestClient) -> None:
    body = client.get("/api/overview").json()
    assert body["tenant"] is None and body["frameworks"] == [] and body["tools"] == []


def test_overview_during_the_mfa_drift(client: TestClient, story: Session) -> None:
    body = client.get("/api/overview", params={"at": "2026-10-03T12:00:00Z"}).json()
    assert body["tenant"]["displayName"] == "Harbourline Dental Group (fictional)"
    nist = next(f for f in body["frameworks"] if f["key"] == "nist-csf-2")
    assert nist["controlCount"] == 106
    assert (
        sum(
            nist["counts"][s]
            for s in ("failing", "partial", "no_evidence", "excepted", "satisfied")
        )
        == 106
    )
    assert not any("%" in str(v) or "score" in k.lower() for k, v in nist.items())
    drift = [(d["checkRef"], d["before"], d["after"]) for d in body["drift"]]
    assert ("maester:MT.1007", "pass", "fail") in drift
    mfa = next(d for d in body["drift"] if d["checkRef"] == "maester:MT.1007")
    assert mfa["regression"] and mfa["executedAt"].startswith("2026-10-01")
    maester = next(t for t in body["tools"] if t["tool"] == "maester")
    assert maester["daysCollected"] == 30 and maester["daysUnknown"] == 0


def test_overview_shows_the_outage_as_unknown_days(client: TestClient, story: Session) -> None:
    body = client.get("/api/overview", params={"at": "2026-11-03T12:00:00Z"}).json()
    maester = next(t for t in body["tools"] if t["tool"] == "maester")
    # Days 60-64 (2026-10-30 to 2026-11-03) had no run.
    assert maester["latestExecutedAt"].startswith("2026-10-29")
    assert maester["daysUnknown"] == 5 and maester["daysCollected"] == 25
    scuba = next(f for f in body["frameworks"] if f["key"] == "cisa-scuba")
    assert scuba["counts"]["stale"] > 100
    # The exception is active and expires within 30 days.
    assert [(e["controlRef"], e["state"]) for e in body["exceptions"]] == [
        ("MS.AAD.1.1v1", "active")
    ]


def test_overview_lists_a_recently_expired_exception(client: TestClient, story: Session) -> None:
    body = client.get("/api/overview", params={"at": "2026-11-29T12:00:00Z"}).json()
    assert [(e["controlRef"], e["state"]) for e in body["exceptions"]] == [
        ("MS.AAD.1.1v1", "expired")
    ]
    privileged = next(d for d in body["drift"] if d["checkRef"] == "maester:MT.1032")
    assert (privileged["before"], privileged["after"]) == ("pass", "manual")


def test_overview_lists_stale_rulings(client: TestClient, story: Session) -> None:
    created = client.post(
        "/api/dockets/nist-csf-2/controls/GV.PO-01/rulings",
        json={"decision": "effective", "note": "Policy signed (fictional).", "freshnessDays": 1},
    )
    assert created.status_code == 201
    later = client.get("/api/overview", params={"at": "2099-01-01T00:00:00Z"}).json()
    (row,) = later["staleRulings"]
    assert row["controlRef"] == "GV.PO-01" and "freshness window" in row["reasons"][0]


def test_run_diff_defaults_to_the_previous_run(client: TestClient, story: Session) -> None:
    runs = client.get("/api/runs", params={"tool": "maester", "limit": 500}).json()
    by_day = {r["executedAt"][:10]: r for r in runs}
    mfa_off = by_day["2026-10-01"]
    diff = client.get(f"/api/runs/{mfa_off['id']}/diff").json()
    assert diff["before"]["executedAt"].startswith("2026-09-30")
    assert diff["counts"]["new_fail"] >= 1
    first = diff["changes"][0]
    assert first["kind"] == "new_fail" and first["title"]
    assert any(c["checkRef"] == "maester:MT.1007" and c["after"] == "fail" for c in diff["changes"])

    # Explicit comparison works in either order; the older run is always "before".
    restored = by_day["2026-10-04"]
    pair = client.get(f"/api/runs/{mfa_off['id']}/diff", params={"against": restored["id"]}).json()
    assert pair["before"]["id"] == mfa_off["id"] and pair["after"]["id"] == restored["id"]
    assert any(
        c["checkRef"] == "maester:MT.1007" and c["kind"] == "new_pass" for c in pair["changes"]
    )


def test_run_diff_errors(client: TestClient, story: Session) -> None:
    maester = client.get("/api/runs", params={"tool": "maester", "limit": 500}).json()
    scuba = client.get("/api/runs", params={"tool": "scubagear", "limit": 1}).json()
    oldest = maester[-1]
    first = client.get(f"/api/runs/{oldest['id']}/diff")
    assert first.status_code == 404 and "first run" in first.json()["detail"]
    mixed = client.get(f"/api/runs/{oldest['id']}/diff", params={"against": scuba[0]["id"]})
    assert mixed.status_code == 422 and "same tool" in mixed.json()["detail"]
    same = client.get(f"/api/runs/{oldest['id']}/diff", params={"against": oldest["id"]})
    assert same.status_code == 422
