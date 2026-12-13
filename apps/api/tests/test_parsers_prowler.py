"""Prowler JSON-OCSF parser: contract, roll-up rules, refusals and fuzzing (v2 M1)."""

from __future__ import annotations

import contextlib
import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from adjudicator.parsers import ParseError, detect_tool, parse_for_tool, prowler

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = (
    ROOT / "fixtures" / "contract" / "prowler" / "v5.56" / "prowler-output-harbourline.ocsf.json"
)


def _records() -> list[dict[str, Any]]:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def _encode(records: list[dict[str, Any]]) -> bytes:
    return json.dumps(records).encode("utf-8")


def _by_ref(run: Any) -> dict[str, Any]:
    return {r.check_ref: r for r in run.results}


def test_prowler_contract() -> None:
    run = prowler.parse(CONTRACT.read_bytes())
    assert run.tool == "prowler"
    assert run.parser_version == "prowler-ocsf-1"
    assert run.tool_version == "5.56.0"
    assert run.executed_at == datetime(2026, 11, 29, 8, 0, tzinfo=UTC)
    assert run.tenant_guid == "d5ffead2-0555-4abc-b5f0-734ccd124d13"
    assert run.tenant_name == "Harbourline Dental Group (fictional)"
    assert run.tenant_domain == "harbourline.example"
    results = _by_ref(run)
    assert len(results) == 5

    cloud_only = results["prowler:entra_admin_users_cloud_only"]
    assert cloud_only.outcome == "pass"
    assert cloud_only.attributes["resources"] == 3
    assert cloud_only.attributes["compliance"] == {"CIS-7.0": ["1.1.1"]}
    assert (
        cloud_only.help_url == "https://docs.prowler.com/checks/m365/entra_admin_users_cloud_only"
    )
    assert cloud_only.severity == "High"
    assert cloud_only.attributes["service"] == "entra"

    # One failing resource out of two fails the check, and the detail names it.
    groups = results["prowler:admincenter_groups_not_public_visibility"]
    assert groups.outcome == "fail"
    assert groups.attributes["counts"] == {
        "pass": 1,
        "fail": 1,
        "manual": 0,
        "error": 0,
        "muted": 0,
    }
    assert "Clinic Social is public" in groups.details
    assert groups.details.startswith("Prowler checked 2 resources: 1 fail, 1 pass.")

    assert results["prowler:defender_antiphishing_policy_configured"].outcome == "manual"

    # A muted failure is the owner's omission, never a pass.
    muted = results["prowler:admincenter_external_calendar_sharing_disabled"]
    assert muted.outcome == "skipped"
    assert muted.original_outcome == "fail"
    assert muted.override == "omitted"
    assert muted.override_note == "Muted in Prowler."


def test_detected_as_prowler() -> None:
    assert detect_tool(CONTRACT.read_bytes()) == "prowler"


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("PASS", "pass"),
        ("FAIL", "fail"),
        ("MANUAL", "manual"),
        ("pass", "pass"),
        ("Other", "error"),
        (None, "error"),
        (3, "error"),
    ],
)
def test_status_mapping(label: object, expected: str) -> None:
    assert prowler.map_status(label) == expected


def test_unmuted_fail_wins_over_muted_and_pass() -> None:
    records = _records()
    base = records[0]
    rows = []
    for status, muted in (("PASS", False), ("FAIL", True), ("FAIL", False), ("MANUAL", False)):
        row = copy.deepcopy(base)
        row["status_code"] = status
        row["status"] = "Suppressed" if muted else "New"
        rows.append(row)
    result = prowler.parse(_encode(rows)).results[0]
    assert result.outcome == "fail"
    assert result.override is None
    assert result.attributes["counts"]["muted"] == 1


def test_only_muted_passes_stay_skipped_with_original_pass() -> None:
    row = copy.deepcopy(_records()[0])
    row["status"] = "Suppressed"
    result = prowler.parse(_encode([row])).results[0]
    assert (result.outcome, result.original_outcome, result.override) == (
        "skipped",
        "pass",
        "omitted",
    )


def test_muted_by_status_id_alone() -> None:
    row = copy.deepcopy(_records()[0])
    row.pop("status")
    row["status_id"] = 3
    assert prowler.parse(_encode([row])).results[0].outcome == "skipped"


def test_detail_lines_are_capped() -> None:
    base = next(r for r in _records() if r["status_code"] == "FAIL" and r["status"] == "New")
    rows = []
    for i in range(12):
        row = copy.deepcopy(base)
        row["status_detail"] = f"Finding {i}."
        rows.append(row)
    result = prowler.parse(_encode(rows)).results[0]
    assert result.details.count("Finding ") == prowler.MAX_DETAIL_LINES
    assert result.details.endswith("More findings are in the stored Prowler file.")


def test_epoch_time_is_used_when_time_dt_is_missing() -> None:
    row = copy.deepcopy(_records()[0])
    row.pop("time_dt")
    row["time"] = 1795939200
    assert prowler.parse(_encode([row])).executed_at == datetime(2026, 11, 29, 8, 0, tzinfo=UTC)


def test_other_providers_are_refused_by_name() -> None:
    row = copy.deepcopy(_records()[0])
    row["cloud"]["provider"] = "aws"
    with pytest.raises(ParseError, match="Prowler output for aws"):
        prowler.parse(_encode([row]))


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"[]", "doesn't look like Prowler output"),
        (b'{"Tests": []}', "doesn't look like Prowler output"),
        (json.dumps([{"metadata": {"event_code": "x"}}]).encode(), "doesn't look like Prowler"),
    ],
)
def test_refusals_are_specific(data: bytes, message: str) -> None:
    with pytest.raises(ParseError, match=message):
        prowler.parse(data)


def test_bad_check_id_and_missing_time_are_refused() -> None:
    row = copy.deepcopy(_records()[0])
    row["metadata"]["event_code"] = "bad id; rm -rf"
    with pytest.raises(ParseError, match="invalid check ID"):
        prowler.parse(_encode([row]))
    row = copy.deepcopy(_records()[0])
    row.pop("time_dt")
    row.pop("time")
    with pytest.raises(ParseError, match="has a time"):
        prowler.parse(_encode([row]))


def test_wrong_tool_names_prowler() -> None:
    with pytest.raises(ParseError, match="This is Prowler output, not Maester"):
        parse_for_tool("maester", CONTRACT.read_bytes())


def test_non_https_references_are_dropped() -> None:
    row = copy.deepcopy(_records()[0])
    row["remediation"]["references"] = ["javascript:alert(1)", "http://plain.example"]
    assert prowler.parse(_encode([row])).results[0].help_url is None


# ------------------------------------------------------------------ fuzzing

FUZZ = settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
_text = st.one_of(st.none(), st.integers(), st.text(max_size=30))
prowler_like = st.lists(
    st.fixed_dictionaries(
        {
            "metadata": st.fixed_dictionaries(
                {
                    "event_code": st.text(max_size=20),
                    "product": st.fixed_dictionaries(
                        {"name": st.just("Prowler"), "version": _text}
                    ),
                }
            ),
            "status_code": _text,
            "status": _text,
            "status_detail": _text,
            "finding_info": st.fixed_dictionaries({"title": _text}),
            "time_dt": _text,
            "time": st.one_of(st.none(), st.integers(min_value=-10, max_value=10**12)),
            "unmapped": st.fixed_dictionaries(
                {
                    "compliance": st.dictionaries(
                        st.text(max_size=8), st.lists(_text, max_size=3), max_size=3
                    )
                }
            ),
            "cloud": st.fixed_dictionaries({"provider": st.sampled_from(["m365", "aws", ""])}),
        }
    ),
    min_size=1,
    max_size=4,
)


@FUZZ
@given(st.binary(max_size=400))
def test_fuzz_arbitrary_bytes_never_crash(data: bytes) -> None:
    with contextlib.suppress(ParseError):
        prowler.parse(data)


@FUZZ
@given(prowler_like)
def test_fuzz_prowler_shaped_documents(document: list[dict[str, Any]]) -> None:
    try:
        run = prowler.parse(json.dumps(document).encode("utf-8"))
    except ParseError:
        return
    assert run.results and all(r.check_ref.startswith("prowler:") for r in run.results)
    for result in run.results:
        assert result.outcome in ("pass", "fail", "manual", "error", "skipped")
