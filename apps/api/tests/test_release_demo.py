"""The fictional day-95 snapshot used only for the v1.1 release GIF."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "demo" / "later_snapshot.py"
DAY_88 = ROOT / "fixtures" / "harbourline-identity" / "snapshot-day-088.json"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("later_snapshot", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _role_rows(recording: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        row
        for url, response in recording["responses"].items()
        if url.startswith("/v1.0/roleManagement/directory/roleAssignments")
        for row in response["body"]["value"]
    ]


def test_day_95_removes_exactly_the_two_global_admin_roles_and_nothing_else() -> None:
    script = _script()
    day_88 = json.loads(DAY_88.read_text(encoding="utf-8"))
    original = copy.deepcopy(day_88)
    day_95 = script.day_95_recording(day_88)

    assert day_88 == original  # the fixture itself is never changed
    assert day_95["takenAt"] == "2026-12-04T05:30:00Z"
    before, after = _role_rows(day_88), _role_rows(day_95)
    removed = [row for row in before if row not in after]
    assert len(removed) == 2
    assert {r["principalId"] for r in removed} == set(script.REMOVED_FROM)
    assert {r["roleDefinitionId"] for r in removed} == {script.GLOBAL_ADMINISTRATOR}
    # Everything except the role assignments is the day-88 recording, unchanged.
    for url, response in day_95["responses"].items():
        if not url.startswith("/v1.0/roleManagement/directory/roleAssignments"):
            assert response == day_88["responses"][url]
