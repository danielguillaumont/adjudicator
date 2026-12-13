"""Parser contract tests, refusals and fuzzing (BUILD_PLAN.md Phase 2)."""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from adjudicator.parsers import ParseError, detect_tool, maester, parse_for_tool, scubagear
from adjudicator.parsers.common import MAX_JSON_DEPTH, check_json_depth, parse_timestamp
from adjudicator.parsers.html_text import html_to_text

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "fixtures" / "contract"
STORY_DIR = ROOT / "fixtures" / "harbourline"
SCUBA_SAMPLE = CONTRACT / "scubagear" / "v2.0.0" / "ScubaResults_sample.json"
MAESTER_21 = CONTRACT / "maester" / "v2.1" / "TestResults-contract.json"
MAESTER_1X = CONTRACT / "maester" / "v1.x" / "TestResults-contract.json"


def _by_ref(run: Any) -> dict[str, Any]:
    return {r.check_ref: r for r in run.results}


def _story_file(tool: str, day: int) -> bytes:
    story = json.loads((STORY_DIR / "story.json").read_text(encoding="utf-8"))
    entry = next(f for f in story["files"] if f["tool"] == tool and f["day"] == day)
    return (STORY_DIR / entry["path"]).read_bytes()


# ------------------------------------------------------------------ contracts


def test_scubagear_v2_contract() -> None:
    raw = SCUBA_SAMPLE.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    run = scubagear.parse(raw)
    assert (run.tool, run.tool_version, run.parser_version) == ("scubagear", "2.0.0", "scubagear-1")
    assert run.executed_at == datetime(2026, 10, 15, 21, 46, 53, 179000, tzinfo=UTC)
    assert run.tenant_domain == "harbourline.example"
    assert len(run.results) == 109
    outcomes = {r.outcome for r in run.results}
    assert outcomes == {"pass", "fail", "warn", "manual"}
    results = _by_ref(run)
    assert results["scuba:MS.AAD.1.1v1"].outcome == "fail"
    first = results["scuba:MS.AAD.1.1v1"]
    assert first.title.startswith("Legacy authentication SHALL be blocked")
    assert first.help_url and first.help_url.startswith("https://")
    for result in run.results:
        assert "<" not in result.title and "policy-indicators" not in result.title
        assert result.severity and result.severity.split("/")[0] in {"Shall", "Should"}
        assert result.attributes["product"] in {
            "AAD",
            "Defender",
            "EXO",
            "PowerBI",
            "PowerPlatform",
            "SecuritySuite",
            "SharePoint",
            "Teams",
        }


def test_maester_v21_contract_maps_every_result() -> None:
    run = maester.parse(MAESTER_21.read_bytes())
    assert (run.tool, run.tool_version, run.parser_version) == ("maester", "2.1.0", "maester-2")
    assert run.tenant_domain == "harbourline.example"
    results = _by_ref(run)
    assert {ref: r.outcome for ref, r in results.items()} == {
        "maester:MT.1001": "pass",
        "maester:MT.1007": "fail",
        "maester:MT.1012": "skipped",
        "maester:MT.1068": "skipped",
        "maester:MT.1039": "error",
        "maester:MT.1032": "manual",
    }
    skipped = results["maester:MT.1012"]
    assert skipped.details == "This test requires a Microsoft Entra ID P2 licence."
    assert results["maester:MT.1007"].attributes["tag"] == ["Maester", "Security", "All", "MT.1007"]
    assert results["maester:MT.1039"].attributes["block"] == "Maester/Exchange"
    assert results["maester:MT.1001"].help_url == "https://maester.dev/docs/tests/MT.1001"


def test_maester_v1_contract_info_and_long_fractions() -> None:
    run = maester.parse(MAESTER_1X.read_bytes())
    assert run.tool_version == "1.3.0"
    assert run.executed_at == datetime(2026, 8, 15, 6, 2, 44, 123456, tzinfo=UTC)
    results = _by_ref(run)
    assert results["maester:CUSTOM.0001"].outcome == "not_applicable"
    assert results["maester:MT.1068"].outcome == "skipped"


def test_generated_story_files_all_parse() -> None:
    story = json.loads((STORY_DIR / "story.json").read_text(encoding="utf-8"))
    for entry in story["files"]:
        run = parse_for_tool(entry["tool"], (STORY_DIR / entry["path"]).read_bytes())
        assert run.tenant_guid == story["tenant"]["tenant_guid"]
        assert run.executed_at.isoformat().startswith(entry["executed_at"][:10])


def test_scubagear_owner_overrides_keep_original_and_adjusted() -> None:
    results = _by_ref(scubagear.parse(_story_file("scubagear", 5)))
    omitted = results["scuba:MS.TEAMS.5.1v2"]
    assert (omitted.outcome, omitted.original_outcome, omitted.override) == (
        "skipped",
        "warn",
        "omitted",
    )
    assert omitted.override_note == "Teams apps are managed by the MSP (fictional)."
    assert omitted.attributes["resolutionDate"] == "2027-03-31"
    wrong = results["scuba:MS.EXO.3.1v1"]
    assert (wrong.outcome, wrong.original_outcome, wrong.override) == (
        "manual",
        "fail",
        "incorrect",
    )
    plain = results["scuba:MS.AAD.3.2v2"]
    assert (plain.original_outcome, plain.override) == (None, None)


def test_story_drift_is_visible_through_the_parser() -> None:
    assert _by_ref(maester.parse(_story_file("maester", 31)))["maester:MT.1007"].outcome == "fail"
    assert _by_ref(maester.parse(_story_file("maester", 34)))["maester:MT.1007"].outcome == "pass"
    assert (
        _by_ref(scubagear.parse(_story_file("scubagear", 33)))["scuba:MS.AAD.3.2v2"].outcome
        == "fail"
    )


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Pass", "pass"),
        ("Fail", "fail"),
        ("Warning", "warn"),
        ("N/A", "manual"),
        ("Error", "error"),
        ("Error - Test results missing", "error"),
        ("-", "skipped"),
        ("Something new", "error"),
        (None, "error"),
    ],
)
def test_scubagear_result_mapping(label: object, expected: str) -> None:
    assert scubagear.map_result(label) == expected


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Passed", "pass"),
        ("Failed", "fail"),
        ("Skipped", "skipped"),
        ("NotRun", "skipped"),
        ("Error", "error"),
        ("Investigate", "manual"),
        ("Info", "not_applicable"),
        ("Unknown", "error"),
    ],
)
def test_maester_result_mapping(label: str, expected: str) -> None:
    assert maester.map_result(label) == expected


# ------------------------------------------------------------------- refusals


def test_wrong_tool_names_the_right_one() -> None:
    with pytest.raises(ParseError, match="This is Maester output, not ScubaGear"):
        parse_for_tool("scubagear", MAESTER_21.read_bytes())
    with pytest.raises(ParseError, match="This is ScubaGear output, not Maester"):
        parse_for_tool("maester", SCUBA_SAMPLE.read_bytes())
    assert detect_tool(MAESTER_1X.read_bytes()) == "maester"
    assert detect_tool(b"[1, 2]") is None


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "empty"),
        (b"   \n", "empty"),
        (b"\xff\xfe{\x00}", "not UTF-8"),
        (b"{not json", "not valid JSON"),
        (b"[]", "doesn't look like ScubaGear"),
        (b'{"MetaData": {}, "Results": {}}', "no control results"),
        (b'{"MetaData": {"Tool": "Other"}, "Results": {}}', "not ScubaGear"),
        (b'{"MetaData": {}, "Results": {"AAD": {}}}', "not a list of groups"),
        (
            b'{"MetaData": {}, "Results": {"AAD": [{"Controls": [{"Result": "Pass"}]}]}}',
            "Control ID",
        ),
    ],
)
def test_scubagear_refusals_are_specific(data: bytes, message: str) -> None:
    with pytest.raises(ParseError, match=message):
        scubagear.parse(data)


def test_missing_timestamp_is_refused() -> None:
    doc = {
        "MetaData": {},
        "Results": {"AAD": [{"Controls": [{"Control ID": "X", "Result": "Pass"}]}]},
    }
    with pytest.raises(ParseError, match="TimestampZulu is missing"):
        scubagear.parse(json.dumps(doc).encode())
    with pytest.raises(ParseError, match="not an ISO 8601"):
        parse_timestamp("yesterday", field_name="ExecutedAt")


def test_maester_refusals_are_specific() -> None:
    with pytest.raises(ParseError, match="doesn't look like Maester"):
        maester.parse(b'{"Tests": "nope", "ExecutedAt": "2026-09-01T06:00:00Z"}')
    with pytest.raises(ParseError, match="no Id"):
        maester.parse(b'{"Tests": [{"Result": "Passed"}], "ExecutedAt": "2026-09-01T06:00:00Z"}')
    with pytest.raises(ParseError, match="no test results"):
        maester.parse(b'{"Tests": [], "ExecutedAt": "2026-09-01T06:00:00Z"}')


def test_size_and_depth_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    deep = ("[" * (MAX_JSON_DEPTH + 1) + "]" * (MAX_JSON_DEPTH + 1)).encode()
    with pytest.raises(ParseError, match="nested more than"):
        maester.parse(deep)
    check_json_depth('{"a": "[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[["}')
    from adjudicator.parsers import common

    monkeypatch.setattr(common, "MAX_UPLOAD_BYTES", 10)
    with pytest.raises(ParseError, match="larger than"):
        maester.parse(b'{"Tests": [], "x": 1}')


def test_html_is_stripped_with_a_parser_not_a_regex() -> None:
    fragment = (
        "MFA <b>SHALL</b> be &amp; stay on.<script>alert('x')</script><style>p{}</style>"
        "<div class='policy-indicators'><span>Configurable</span></div><img src=x onerror=alert(1)>"
        "<a href='javascript:alert(1)'>link</a><br/>done</p></div>"
    )
    text = html_to_text(fragment, drop_classes=frozenset({"policy-indicators"}))
    assert text == "MFA SHALL be & stay on. link done"
    assert html_to_text("<div><div>unbalanced") == "unbalanced"
    assert html_to_text("a < b > c") == "a < b > c"


# -------------------------------------------------------------------- fuzzing

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=20),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=12), children, max_size=4)
    ),
    max_leaves=30,
)

maester_like = st.fixed_dictionaries(
    {
        "ExecutedAt": st.one_of(st.text(max_size=30), st.just("2026-09-01T06:00:00Z"), json_values),
        "Tests": st.lists(
            st.one_of(
                json_values,
                st.fixed_dictionaries(
                    {
                        "Id": st.one_of(st.text(max_size=20), json_values),
                        "Name": st.one_of(st.text(max_size=30), json_values),
                        "Result": st.one_of(
                            st.sampled_from(["Passed", "Failed", "Skipped", "Info"]), json_values
                        ),
                        "ResultDetail": json_values,
                        "Tag": json_values,
                        "Severity": json_values,
                        "HelpUrl": json_values,
                    }
                ),
            ),
            max_size=4,
        ),
        "CurrentVersion": json_values,
        "TenantId": json_values,
        "TenantName": json_values,
        "Account": json_values,
    }
)

scuba_control = st.fixed_dictionaries(
    {
        "Control ID": st.one_of(st.text(max_size=20), json_values),
        "Requirement": st.one_of(st.text(max_size=60), json_values),
        "Result": st.one_of(
            st.sampled_from(["Pass", "Fail", "Omitted", "Incorrect result", "N/A", "-"]),
            json_values,
        ),
        "Criticality": json_values,
        "Details": st.one_of(st.text(max_size=60), json_values),
        "OmittedEvaluationResult": json_values,
        "IncorrectResult": json_values,
        "Comments": json_values,
        "ResolutionDate": json_values,
    }
)
scuba_like = st.fixed_dictionaries(
    {
        "MetaData": st.one_of(
            json_values,
            st.fixed_dictionaries(
                {
                    "TimestampZulu": st.one_of(st.just("2026-09-05T07:00:00.000Z"), json_values),
                    "Tool": st.one_of(st.just("ScubaGear"), json_values),
                    "ToolVersion": json_values,
                    "TenantId": json_values,
                    "DomainName": json_values,
                }
            ),
        ),
        "Results": st.one_of(
            json_values,
            st.dictionaries(
                st.text(max_size=8),
                st.lists(
                    st.one_of(
                        json_values,
                        st.fixed_dictionaries(
                            {
                                "GroupName": json_values,
                                "Controls": st.lists(scuba_control, max_size=3),
                            }
                        ),
                    ),
                    max_size=3,
                ),
                max_size=3,
            ),
        ),
    }
)

FUZZ = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@FUZZ
@given(st.binary(max_size=400))
def test_fuzz_arbitrary_bytes_never_crash(data: bytes) -> None:
    for parse in (scubagear.parse, maester.parse):
        with contextlib.suppress(ParseError):
            parse(data)


@FUZZ
@given(json_values)
def test_fuzz_arbitrary_json_never_crashes(document: object) -> None:
    data = json.dumps(document).encode()
    for tool in ("scubagear", "maester"):
        with contextlib.suppress(ParseError):
            parse_for_tool(tool, data)  # type: ignore[arg-type]


@FUZZ
@given(maester_like)
def test_fuzz_maester_shaped_documents(document: dict[str, Any]) -> None:
    try:
        run = maester.parse(json.dumps(document).encode())
    except ParseError:
        return
    assert run.results and all(r.check_ref.startswith("maester:") for r in run.results)


@FUZZ
@given(scuba_like)
def test_fuzz_scubagear_shaped_documents(document: dict[str, Any]) -> None:
    try:
        run = scubagear.parse(json.dumps(document).encode("utf-8"))
    except ParseError:
        return
    assert run.results and all(r.check_ref.startswith("scuba:") for r in run.results)
    for result in run.results:
        assert "<script" not in result.title.lower()


MAESTER_MERGED = CONTRACT / "maester" / "v2.1" / "MultiTenantReport-contract.json"


def test_maester_multi_tenant_report_splits_into_one_run_per_tenant() -> None:
    from adjudicator.parsers import parse_runs_for_tool

    runs = parse_runs_for_tool("maester", MAESTER_MERGED.read_bytes())
    assert [r.tenant_name for r in runs] == [
        "Harbourline Dental Group (fictional)",
        "Larchmont Legal LLP (fictional)",
    ]
    assert {r.tool_version for r in runs} == {"2.1.0"}
    assert _by_ref(runs[0])["maester:MT.1007"].outcome == "fail"
    assert _by_ref(runs[1])["maester:MT.1007"].outcome == "pass"
    assert runs[1].tenant_domain == "larchmont.example"


def test_maester_multi_tenant_report_needs_the_whole_import() -> None:
    with pytest.raises(ParseError, match="multi-tenant Maester report with 2 tenants"):
        maester.parse(MAESTER_MERGED.read_bytes())


def test_maester_single_tenant_merged_report_is_one_run() -> None:
    document = json.loads(MAESTER_MERGED.read_text(encoding="utf-8"))
    document["Tenants"] = document["Tenants"][:1]
    run = maester.parse(json.dumps(document).encode())
    assert run.tenant_name == "Harbourline Dental Group (fictional)"


def test_maester_merged_duplicate_or_missing_tenants_are_refused() -> None:
    document = json.loads(MAESTER_MERGED.read_text(encoding="utf-8"))
    document["Tenants"][1]["TenantId"] = document["Tenants"][0]["TenantId"]
    with pytest.raises(ParseError, match="appears more than once"):
        maester.parse_merged(json.dumps(document).encode())
    document["Tenants"][1].pop("TenantId")
    with pytest.raises(ParseError, match="has no TenantId"):
        maester.parse_merged(json.dumps(document).encode())


def test_supported_versions_table_matches_the_fixtures() -> None:
    from adjudicator.supported_versions import table

    docs = (ROOT / "docs" / "importing.md").read_text(encoding="utf-8")
    assert table(CONTRACT) in docs, (
        "docs/importing.md is out of date: paste the output of "
        "adjudicator.supported_versions.table(fixtures/contract)."
    )
