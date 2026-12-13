"""The supported tool versions table, built from the parser contract fixtures. Pure.

Every row is a fixture under ``fixtures/contract/`` that the contract tests parse, so the
table in docs/importing.md can't claim support that isn't tested
(``test_supported_versions_table_matches_the_fixtures``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from adjudicator.parsers import LABELS, parse_runs_for_tool

START: Final = "<!-- supported-versions:start -->"
END: Final = "<!-- supported-versions:end -->"
_TOOLS: Final = ("maester", "scubagear", "prowler")
_SHAPES: Final = {
    "MultiTenantReport": "multi-tenant report (Merge-MtMaesterResult)",
}


def rows(contract_dir: Path) -> list[tuple[str, str, str, str]]:
    """(tool label, tool version, shape, parser version) for every contract fixture."""
    out: list[tuple[str, str, str, str]] = []
    for tool in _TOOLS:
        for path in sorted((contract_dir / tool).rglob("*.json")):
            runs = parse_runs_for_tool(tool, path.read_bytes())
            shape = next((v for k, v in _SHAPES.items() if path.name.startswith(k)), "results file")
            if len(runs) > 1:
                shape = f"{shape}, {len(runs)} tenants"
            out.append((LABELS[tool], runs[0].tool_version, shape, runs[0].parser_version))
    return out


def table(contract_dir: Path) -> str:
    lines = [
        START,
        "| Tool | Version tested | File | Parser |",
        "| --- | --- | --- | --- |",
        *(f"| {t} | {v} | {s} | `{p}` |" for t, v, s, p in rows(contract_dir)),
        END,
    ]
    return "\n".join(lines)
