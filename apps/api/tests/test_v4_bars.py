"""v4 bars that aren't covered elsewhere (docs/roadmap/v4-plan.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from adjudicator.graph_auth import DELEGATED_SCOPES
from adjudicator.identity_collect import PERMISSIONS

ROOT = Path(__file__).resolve().parents[3]

# The read-only set as of v3.0.0. v4's analysis (workloads, paths to tier 0, separation of
# duties, risk, review quality) works on existing snapshots, so nothing may be added.
V3_PERMISSIONS = {
    "LicenseAssignment.Read.All",
    "User.Read.All",
    "AuditLog.Read.All",
    "RoleManagement.Read.Directory",
    "GroupMember.Read.All",
    "Application.Read.All",
    "Directory.Read.All",
}


def test_no_new_graph_permission_and_collection_stays_read_only() -> None:
    assert set(PERMISSIONS.values()) == V3_PERMISSIONS
    delegated = {s.removeprefix("https://graph.microsoft.com/") for s in DELEGATED_SCOPES}
    assert delegated == V3_PERMISSIONS
    assert not any("ReadWrite" in p or ".Write" in p for p in delegated)


def test_every_sod_rule_has_a_passing_expect_block(capsys: pytest.CaptureFixture[str]) -> None:
    from adjudicator.cli import main

    rules = [str(ROOT / "catalogs/sod"), str(ROOT / "fixtures/pemberton-sod")]
    code = main(["sod", "test", "--rules", rules[0], "--rules", rules[1]])
    out = capsys.readouterr().out
    assert code == 0, out
    assert out.strip() == "All 4 rule(s) with expect blocks behave as expected (4 loaded)."


def test_each_separate_collector_needs_exactly_one_documented_read_permission() -> None:
    """TCM (v2) and Conditional Access (v5 M1) are separate commands, one permission each."""
    from adjudicator.ca_collect import PERMISSION as CA
    from adjudicator.posture_collect import AUTH_METHODS_PERMISSION as METHODS
    from adjudicator.posture_collect import SECURE_SCORE_PERMISSION as SCORE
    from adjudicator.tcm_collect import PERMISSION as TCM

    # v5 adds three, each read-only, each for its own command (docs/roadmap/v5-plan.md).
    assert (TCM, CA, METHODS, SCORE) == (
        "ConfigurationMonitoring.Read.All",
        "Policy.Read.All",
        "Policy.Read.AuthenticationMethod",
        "SecurityEvents.Read.All",
    )
    docs = (ROOT / "docs/graph-permissions.md").read_text(encoding="utf-8")
    for permission in (TCM, CA, METHODS, SCORE):
        assert f"| `{permission}` |" in docs
        assert "Write" not in permission
