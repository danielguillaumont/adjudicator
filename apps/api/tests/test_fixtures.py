"""The fixture generator is deterministic and tells the scripted story (BUILD_PLAN.md Phase 1)."""

from __future__ import annotations

import hashlib
import importlib.util
import ipaddress
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures"
COMMITTED = FIXTURES / "harbourline"
SAMPLE_TENANT = "ca08493a-c9c8-4db0-a9e8-d3b4bafac269"  # CISA's sample tenant, must never appear

EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
CIS_REFS = re.compile(r'"CIS-[\d.]+":\s*\[[^\]]*\]')
IPV4 = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})(?:/\d+)?\b")
IPV6 = re.compile(r"\b([0-9a-f]{1,4}(?::[0-9a-f]{0,4}){2,7})(?:/\d+)?\b", re.I)
DOC_NETS = [
    ipaddress.ip_network(n)
    for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
]
# Public addresses inside CC0 control text (not people), allowed verbatim.
ALLOWED_EMAIL_DOMAINS = {"harbourline.example", "dmarc.cyber.dhs.gov"}


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "fixture_generate", ROOT / "scripts/fixtures/generate.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["fixture_generate"] = module
    spec.loader.exec_module(module)
    return module


gen = _load_generator()


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture(scope="module")
def story() -> dict[str, Any]:
    return json.loads((COMMITTED / "story.json").read_text(encoding="utf-8"))


def _runs(tool: str) -> Iterator[tuple[int, dict[str, Any]]]:
    data = json.loads((COMMITTED / "story.json").read_text(encoding="utf-8"))
    for entry in data["files"]:
        if entry["tool"] == tool:
            text = (COMMITTED / entry["path"]).read_text(encoding="utf-8-sig")
            yield entry["day"], json.loads(text)


def _maester_result(report: dict[str, Any], test_id: str) -> str:
    return next(t["Result"] for t in report["Tests"] if t["Id"] == test_id)


def _scuba_control(report: dict[str, Any], control_id: str) -> dict[str, Any]:
    for groups in report["Results"].values():
        for group in groups:
            for control in group["Controls"]:
                if control["Control ID"] == control_id:
                    return control  # type: ignore[no-any-return]
    raise KeyError(control_id)


def test_same_seed_gives_byte_identical_files(tmp_path: Path) -> None:
    gen.generate(tmp_path / "a", seed=11)
    gen.generate(tmp_path / "b", seed=11)
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b")


def test_committed_fixtures_match_the_generator(tmp_path: Path) -> None:
    gen.generate(tmp_path / "fresh")
    fresh, committed = _tree(tmp_path / "fresh"), _tree(COMMITTED)
    assert sorted(fresh) == sorted(committed), "Regenerate: python scripts/fixtures/generate.py"
    changed = [name for name in fresh if fresh[name] != committed[name]]
    assert changed == [], f"Committed fixtures are out of date: {changed[:5]}"


def test_a_different_seed_changes_identifiers_not_the_story(tmp_path: Path) -> None:
    other = gen.generate(tmp_path / "other", seed=99)
    base = json.loads((COMMITTED / "story.json").read_text(encoding="utf-8"))
    assert other["tenant"]["tenant_guid"] != base["tenant"]["tenant_guid"]
    assert other["schedule"] == base["schedule"] and other["events"] == base["events"]


def test_story_hashes_match_files(story: dict[str, Any]) -> None:
    for entry in story["files"]:
        assert (
            hashlib.sha256((COMMITTED / entry["path"]).read_bytes()).hexdigest() == entry["sha256"]
        )


def test_schedule_daily_maester_weekly_scubagear_and_outage(story: dict[str, Any]) -> None:
    days = {
        tool: {e["day"] for e in story["files"] if e["tool"] == tool}
        for tool in ("maester", "scubagear")
    }
    outage = set(range(60, 65))
    assert days["maester"] == set(range(1, 91)) - outage
    assert days["scubagear"] == {5, 12, 19, 26, 33, 40, 47, 54, 68, 75, 82, 89}
    assert not (days["maester"] | days["scubagear"]) & outage
    assert story["period"] == {"start": "2026-09-01", "days": 90, "end": "2026-11-29"}


def test_mfa_policy_disabled_for_exactly_three_days() -> None:
    failing = {
        day for day, report in _runs("maester") if _maester_result(report, "MT.1007") == "Failed"
    }
    assert failing == {31, 32, 33}
    scuba = {
        day
        for day, r in _runs("scubagear")
        if _scuba_control(r, "MS.AAD.3.2v2")["Result"] == "Fail"
    }
    assert scuba == {33}


def test_legacy_auth_drift_and_exception(story: dict[str, Any]) -> None:
    for test_id in ("MT.1009", "MT.1033"):
        failing = {day for day, r in _runs("maester") if _maester_result(r, test_id) == "Failed"}
        assert failing == {d for d in range(52, 91) if d not in range(60, 65)}
    scuba = {
        day
        for day, r in _runs("scubagear")
        if _scuba_control(r, "MS.AAD.1.1v1")["Result"] == "Fail"
    }
    assert scuba == {54, 68, 75, 82, 89}
    (exception,) = story["exceptions"]
    assert (exception["control"], exception["starts"], exception["expires"]) == (
        "MS.AAD.1.1v1",
        "2026-10-22",
        "2026-11-21",
    )


def test_new_privileged_assignment_warns_from_day_75() -> None:
    warn = {
        day
        for day, r in _runs("scubagear")
        if _scuba_control(r, "MS.AAD.7.9v1")["Result"] == "Warning"
    }
    assert warn == {75, 82, 89}
    investigate = {
        day for day, r in _runs("maester") if _maester_result(r, "MT.1032") == "Investigate"
    }
    assert min(investigate) == 75


def test_owner_overrides_keep_the_original_result() -> None:
    _, report = next(_runs("scubagear"))
    omitted = _scuba_control(report, "MS.TEAMS.5.1v2")
    assert (omitted["Result"], omitted["OmittedEvaluationResult"], omitted["OriginalResult"]) == (
        "Omitted",
        "Warning",
        "Warning",
    )
    wrong = _scuba_control(report, "MS.EXO.3.1v1")
    assert (wrong["Result"], wrong["IncorrectResult"]) == ("Incorrect result", "Fail")


def test_field_shapes_match_the_real_tools() -> None:
    _, maester = next(_runs("maester"))
    assert {"Result", "ExecutedAt", "TenantId", "Tests", "Blocks", "TotalCount"} <= set(maester)
    assert {"Id", "Title", "Result", "Severity", "Tag", "Block", "ResultDetail", "HelpUrl"} <= set(
        maester["Tests"][0]
    )
    assert maester["TotalCount"] == len(maester["Tests"])
    first_scuba = next(
        e
        for e in json.loads((COMMITTED / "story.json").read_text("utf-8"))["files"]
        if e["tool"] == "scubagear"
    )
    raw = (COMMITTED / first_scuba["path"]).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "ScubaGear writes UTF-8 with a BOM"
    assert re.search(r"ScubaResults_[0-9a-f-]{36}\.json$", first_scuba["path"])
    scuba = json.loads(raw.decode("utf-8-sig"))
    assert {"MetaData", "Summary", "Results"} <= set(scuba)
    control = scuba["Results"]["AAD"][0]["Controls"][0]
    assert {"Control ID", "Requirement", "Result", "Criticality", "Details"} <= set(control)
    assert "<div class='policy-indicators'>" in control["Requirement"]
    assert sum(sum(c.values()) for c in scuba["Summary"].values()) == sum(
        len(g["Controls"]) for groups in scuba["Results"].values() for g in groups
    )


# Published NIST reference files, vendored unchanged (see their READMEs): they carry
# NIST's own contact addresses, not tenant data, so they're not scanned.
VENDORED_REFERENCE = ("fixtures/oscal/schema/", "fixtures/oscal/content/NIST_")


def _all_fixture_text() -> Iterator[tuple[str, str]]:
    for path in sorted(FIXTURES.rglob("*.json")):
        name = path.relative_to(ROOT).as_posix()
        if name.startswith(VENDORED_REFERENCE):
            continue
        yield name, path.read_text(encoding="utf-8-sig")


def test_fixtures_contain_only_fictional_identifiers() -> None:
    for name, text in _all_fixture_text():
        assert SAMPLE_TENANT not in text, name
        assert "tqhjy" not in text.lower(), name
        for domain in EMAIL.findall(text):
            # .example is reserved for documentation (RFC 2606): the fictional partners use it.
            assert domain.lower() in ALLOWED_EMAIL_DOMAINS or domain.lower().endswith(".example"), (
                f"{name}: {domain}"
            )
        # CIS control IDs such as 5.2.2.3 look like IPv4 addresses: skip the compliance lists.
        for match in IPV4.findall(CIS_REFS.sub("", text)):
            if all(0 <= int(part) <= 255 for part in match.split(".")):
                address = ipaddress.ip_address(match)
                assert any(address in net for net in DOC_NETS), f"{name}: {match}"
        for match in IPV6.findall(text):
            try:
                address = ipaddress.ip_address(match)
            except ValueError:
                continue
            assert any(address in net for net in DOC_NETS), f"{name}: {match}"
