"""v4 M0: the 2,000-identity fictional tenant replays through the real collector."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from adjudicator.graph_client import GraphClient
from adjudicator.graph_replay import load_recording, replay_transport
from adjudicator.identity_collect import collect, fixed_clock
from adjudicator.identity_store import store_snapshot
from adjudicator.models import Tenant

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "fixtures/pemberton-identity"


def _raw() -> dict[str, object]:
    story = json.loads((FIXTURE / "story.json").read_text(encoding="utf-8"))
    recording = load_recording(FIXTURE / story["snapshots"][0]["path"])
    taken = datetime.fromisoformat(recording["takenAt"].replace("Z", "+00:00"))
    with GraphClient(
        lambda: "x", transport=replay_transport(recording), sleep=lambda _s: None
    ) as client:
        return collect(client, tenant_guid=story["tenant"]["tenantGuid"], clock=fixed_clock(taken))


def test_story_counts_are_the_promised_size() -> None:
    counts = json.loads((FIXTURE / "story.json").read_text(encoding="utf-8"))["counts"]
    assert counts["members"] + counts["guests"] >= 2000
    assert counts["groups"] >= 280 and counts["servicePrincipals"] >= 150
    assert counts["eligibleRoleAssignments"] > 0


def test_replay_is_complete_with_pim(engine: Engine, data_dir: Path) -> None:
    raw = _raw()
    assert raw["licence"] == {"entraP1": True, "entraP2": True}
    assert "pim" not in raw["unknowns"]  # type: ignore[operator]
    session = Session(engine)
    story = json.loads((FIXTURE / "story.json").read_text(encoding="utf-8"))["tenant"]
    tenant = Tenant(
        display_name=story["displayName"],
        primary_domain=story["primaryDomain"],
        tenant_guid=story["tenantGuid"],
    )
    session.add(tenant)
    session.commit()
    started = time.perf_counter()
    outcome = store_snapshot(session, tenant=tenant, raw=raw, data_dir=data_dir, actor="tests")
    seconds = time.perf_counter() - started
    snapshot = outcome.snapshot
    assert outcome.created and snapshot.completeness == "complete", snapshot.missing_scopes
    counts = snapshot.counts
    assert counts["members"] + counts["guests"] >= 2000, counts
    assert counts["groups"] >= 280 and counts["servicePrincipals"] >= 150, counts
    eligible = list(raw["sections"]["roleEligibilitySchedules"])  # type: ignore[index]
    assert eligible
    assert seconds < 60, f"storing the 2,000-identity snapshot took {seconds:.1f} s"


def test_expected_findings_name_real_objects() -> None:
    expected = json.loads((FIXTURE / "expected.json").read_text(encoding="utf-8"))
    raw = _raw()
    sections = raw["sections"]
    names = {str(u["displayName"]) for u in sections["users"]}  # type: ignore[index]
    names |= {str(g["displayName"]) for g in sections["groups"]}  # type: ignore[index]
    names |= {str(s["displayName"]) for s in sections["servicePrincipals"]}  # type: ignore[index]
    for section in ("tier0", "notTier0", "sod"):
        for item in expected[section]:
            assert item["principal"] in names, item
    assert len({i["planted"] for i in expected["tier0"]}) >= 10


def test_generation_is_deterministic(tmp_path: Path) -> None:
    import subprocess
    import sys

    script = ROOT / "scripts/fixtures/generate_pemberton.py"
    subprocess.run(
        [sys.executable, str(script), "--out", str(tmp_path / "p")], check=True, capture_output=True
    )
    for name in ("snapshot.json", "story.json", "expected.json", "review-labels.json"):
        assert (tmp_path / "p" / name).read_bytes() == (FIXTURE / name).read_bytes(), name


@pytest.mark.parametrize("domain", ["pemberton.example"])
def test_only_fictional_domains(domain: str) -> None:
    text = (FIXTURE / "snapshot.json").read_text(encoding="utf-8")
    assert domain in text and "harbourline.example" not in text
