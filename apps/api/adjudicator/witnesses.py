"""Witness groups: checks from different tools that test the same setting.

Loaded from ``catalogs/witnesses/witnesses.yaml``. The agreement logic itself is pure and lives
in ``status.py`` (``find_disagreement``, ``control_disagreements``); this module loads
and validates the groups and gathers the results the logic needs (ADR 0021).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

import yaml

from adjudicator.status import WitnessGroup, check_tool

SCHEMA: Final = "adjudicator.witnesses/1"
FILE_NAME: Final = "witnesses/witnesses.yaml"
_CHECK = re.compile(r"^(maester|scuba|prowler|tcm):[A-Za-z0-9_.\-]+$")
_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")


class WitnessFileError(ValueError):
    pass


@dataclass(frozen=True)
class WitnessCatalog:
    groups: tuple[WitnessGroup, ...]

    def by_check(self) -> dict[str, tuple[WitnessGroup, ...]]:
        out: dict[str, list[WitnessGroup]] = {}
        for group in self.groups:
            for ref in group.checks:
                out.setdefault(ref, []).append(group)
        return {ref: tuple(groups) for ref, groups in out.items()}

    def related(self, check_refs: Iterable[str]) -> set[str]:
        """Every check that shares a witness group with one of ``check_refs``."""
        index = self.by_check()
        return {w for ref in check_refs for g in index.get(ref, ()) for w in g.checks}


def parse(data: Mapping[str, Any]) -> WitnessCatalog:
    """Validate a witness file. Each group needs checks from at least two tools, and a
    check may belong to one group only, so one disagreement is never counted twice."""
    if data.get("schema") != SCHEMA:
        raise WitnessFileError(f"Expected schema {SCHEMA}.")
    raw = data.get("groups")
    if not isinstance(raw, list) or not raw:
        raise WitnessFileError("No witness groups.")
    groups: list[WitnessGroup] = []
    seen_keys: set[str] = set()
    seen_checks: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise WitnessFileError("Each group must be a mapping.")
        key, title, checks = item.get("key"), item.get("title"), item.get("checks")
        if not isinstance(key, str) or not _KEY.match(key) or key in seen_keys:
            raise WitnessFileError(f"Bad or duplicate group key: {key!r}.")
        if not isinstance(title, str) or not title.strip():
            raise WitnessFileError(f"Group {key} has no title.")
        if not isinstance(checks, list) or not all(
            isinstance(c, str) and _CHECK.match(c) for c in checks
        ):
            raise WitnessFileError(f"Group {key} has a bad check reference.")
        if len({check_tool(c) for c in checks}) < 2:
            raise WitnessFileError(f"Group {key} needs checks from at least two tools.")
        for check in checks:
            if check in seen_checks:
                raise WitnessFileError(
                    f"{check} is in both {seen_checks[check]} and {key}; "
                    "a check belongs to one group."
                )
            seen_checks[check] = key
        note = item.get("note")
        seen_keys.add(key)
        groups.append(
            WitnessGroup(key, title.strip(), tuple(checks), note if isinstance(note, str) else None)
        )
    for pair in data.get("not_equivalent") or []:
        checks = pair.get("checks") if isinstance(pair, dict) else None
        if not isinstance(checks, list) or len(checks) < 2:
            raise WitnessFileError("Each not_equivalent entry lists at least two checks.")
        groups_of = {seen_checks.get(c) for c in checks} - {None}
        if len(groups_of) == 1 and all(c in seen_checks for c in checks):
            raise WitnessFileError(f"{checks} are marked not equivalent but share a group.")
    return WitnessCatalog(tuple(groups))


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> WitnessCatalog:
    return parse(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})


def load(catalog_dir: Path) -> WitnessCatalog:
    """The witness groups shipped with the catalogs; none if the file is absent."""
    path = catalog_dir / FILE_NAME
    if not path.is_file():
        return WitnessCatalog(())
    return _load(str(path), path.stat().st_mtime)


def tools_of(check_refs: Sequence[str]) -> list[str]:
    return sorted({check_tool(r) for r in check_refs})


# ------------------------------------------------------------------ views


@dataclass(frozen=True)
class WitnessCheckView:
    check_ref: str
    outcome: str | None
    executed_at: datetime | None
    run_id: uuid.UUID | None
    fresh: bool
    mapped: bool
    group: str | None


@dataclass(frozen=True)
class WitnessSourceView:
    tool: str
    latest_at: datetime | None
    fresh: bool
    checks: tuple[WitnessCheckView, ...]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def source_views(
    mapped: Sequence[str],
    latest: Mapping[str, Any],
    witness_latest: Mapping[str, Any],
    groups_by_check: Mapping[str, Sequence[WitnessGroup]],
    *,
    at: datetime,
    freshness_days: int,
) -> list[WitnessSourceView]:
    """Which sources cover a control, with each check's latest result and freshness.

    ``latest`` and ``witness_latest`` map a check to an object with ``result`` and
    ``run`` (dockets.LatestResult). Mapped checks come first within each source.
    """
    cutoff = _aware(at) - timedelta(days=freshness_days)
    rows: dict[str, list[WitnessCheckView]] = {}
    for ref, is_mapped in [*((r, True) for r in mapped), *((r, False) for r in witness_latest)]:
        found = latest.get(ref) if is_mapped else witness_latest.get(ref)
        when = _aware(found.run.executed_at) if found is not None else None
        outcome = found.result.outcome if found is not None else None
        groups = groups_by_check.get(ref, ())
        rows.setdefault(check_tool(ref), []).append(
            WitnessCheckView(
                check_ref=ref,
                outcome=outcome,
                executed_at=when,
                run_id=found.run.id if found is not None else None,
                fresh=when is not None and when >= cutoff and outcome != "skipped",
                mapped=is_mapped,
                group=groups[0].key if groups else None,
            )
        )
    views = []
    for tool in sorted(rows):
        checks = tuple(rows[tool])
        stamps = [c.executed_at for c in checks if c.executed_at is not None]
        views.append(
            WitnessSourceView(
                tool=tool,
                latest_at=max(stamps) if stamps else None,
                fresh=any(c.fresh for c in checks),
                checks=checks,
            )
        )
    return views
