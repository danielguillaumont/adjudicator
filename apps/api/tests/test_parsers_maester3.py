"""Maester 3.0 rows and families (parser maester-2, ADR 0022)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from adjudicator import models  # noqa: F401 (tables for the engine fixture)
from adjudicator.parsers import maester

ROOT = Path(__file__).resolve().parents[3]
V30 = ROOT / "fixtures" / "contract" / "maester" / "v3.0" / "TestResults-contract.json"


def _by_ref() -> dict[str, Any]:
    run = maester.parse(V30.read_bytes())
    assert (run.tool_version, run.parser_version) == ("3.0.0", "maester-2")
    return {r.check_ref: r for r in run.results}


def test_a_family_is_one_result_with_its_worst_outcome() -> None:
    results = _by_ref()
    family = results["maester:MT.1033"]
    assert family.outcome == "fail"
    assert not any(ref.startswith("maester:MT.1033.") for ref in results)
    # The NotRun instance is not counted.
    assert family.attributes["instances"] == 3
    assert family.attributes["instanceOutcomes"] == {
        "MT.1033.0": "pass",
        "MT.1033.1": "fail",
        "MT.1033.2": "pass",
    }
    assert family.details is not None
    assert family.details.splitlines()[0] == "3 instances ran: 1 fail, 2 pass."
    assert family.details.splitlines()[1].startswith("MT.1033.1: fail.")
    # The family's title is the shared part, without any one user's name.
    assert family.title == "User should be blocked from using legacy authentication"
    assert family.help_url == "https://maester.dev/docs/tests/MT.1033"


def test_reason_codes() -> None:
    results = _by_ref()
    assert results["maester:MT.1012"].outcome == "not_applicable"  # Skipped, NotApplicable
    assert results["maester:MT.1050"].outcome == "skipped"  # NotRun, NotSelected: no result
    assert results["maester:MT.1039"].outcome == "error"
    assert results["maester:MT.1032"].outcome == "manual"
    assert results["maester:MT.1007"].outcome == "fail"
    assert results["maester:MT.1005"].outcome == "pass"
    assert len(results) == 7


def _doc(rows: list[dict[str, Any]]) -> bytes:
    return json.dumps(
        {"ExecutedAt": "2026-12-01T06:00:00Z", "CurrentVersion": "2.1.0", "Tests": rows}
    ).encode()


def test_repeated_ids_in_2x_no_longer_hide_a_failure() -> None:
    rows = [
        {"Id": "MT.1033", "Title": "Legacy auth blocked (a)", "Result": "Failed"},
        {"Id": "MT.1033", "Title": "Legacy auth blocked (b)", "Result": "Passed"},
    ]
    (result,) = maester.parse(_doc(rows)).results
    assert result.outcome == "fail"  # before maester-2 the last row (Passed) won
    assert result.attributes["instances"] == 2


def test_skipped_instances_do_not_hide_passes_and_all_not_run_stays_skipped() -> None:
    rows = [
        {"Id": "MT.9.0", "ParentId": "MT.9", "Title": "Thing is set (x)", "Result": "Skipped"},
        {"Id": "MT.9.1", "ParentId": "MT.9", "Title": "Thing is set (y)", "Result": "Passed"},
        {"Id": "MT.8.0", "ParentId": "MT.8", "Title": "Other thing (x)", "Result": "NotRun"},
    ]
    results = {r.check_ref: r for r in maester.parse(_doc(rows)).results}
    assert results["maester:MT.9"].outcome == "pass"
    assert results["maester:MT.8"].outcome == "skipped"


def test_a_parent_id_that_does_not_prefix_the_id_is_ignored() -> None:
    rows = [{"Id": "MT.1007", "ParentId": "EVIL", "Title": "MFA for all users", "Result": "Passed"}]
    (result,) = maester.parse(_doc(rows)).results
    assert result.check_ref == "maester:MT.1007"


def test_single_rows_are_unchanged() -> None:
    rows = [{"Id": "MT.1007", "Title": "MFA for all users", "Result": "Failed", "Tag": ["CA"]}]
    (result,) = maester.parse(_doc(rows)).results
    assert result.outcome == "fail" and "instances" not in result.attributes


def test_stored_check_titles_never_carry_a_user(engine: object, data_dir: Path) -> None:
    from sqlalchemy import select

    from adjudicator.database import get_session_factory
    from adjudicator.importer import import_run
    from adjudicator.models import Check

    rows = [
        {
            "Id": "MT.7777",
            "Title": "Legacy auth blocked (pat.kim@harbourline.example)",
            "Result": "Failed",
        },
    ]
    with get_session_factory()() as session:
        import_run(
            session, tool="maester", data=_doc(rows), data_dir=data_dir, demo=True, actor="t"
        )
        title = session.scalar(select(Check.title).where(Check.check_ref == "maester:MT.7777"))
    assert title == "Legacy auth blocked ([user])"


def test_scrub_title_keeps_control_ids() -> None:
    from adjudicator.redaction import scrub_title

    assert (
        scrub_title("CIS 5.2.2.1 for 6f1c9d4e-2b7a-4c3e-9a51-7d0e8b2f4c61")
        == "CIS 5.2.2.1 for [id]"
    )
