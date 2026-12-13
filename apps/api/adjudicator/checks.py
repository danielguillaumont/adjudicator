"""Custom checks as data (v5 M0).

Pure. A check is a TOML table that selects records (identity grants or principals
from a snapshot) with a fixed set of operators and states what must hold for them.
There is no code execution, no expression language and no network: a field, an
operator and a value. Every check carries cases (fictional records with the outcome
they must give), so a rule is tested the moment it's written (``adj checks test``).

Built-in checks live in ``catalogs/checks/``; a tenant adds its own in
``<data dir>/checks/``. Results are imported as a run from the tool
``adjudicator-checks`` and judged like any scanner's (docs/checks.md, ADR 0034).
"""

from __future__ import annotations

import fnmatch
import re
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

CHECK_ID = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)+$")
CHECK_PREFIX: Final = "custom"
TARGETS: Final = ("grants", "principals", "ca_policies", "auth_methods")
MAX_FILE_BYTES: Final = 256 * 1024
MAX_FAILING_SHOWN: Final = 20

Outcome = Literal["pass", "fail", "unknown"]
Record = Mapping[str, Any]
_MISSING: Final = object()


class CheckProblem(ValueError):
    """A check file that can't be used, with the file, the check and the reason."""


# ----------------------------------------------------------------- operators

Operator = Callable[[Any, Any], bool]


def _contains(actual: Any, wanted: Any) -> bool:
    if isinstance(actual, str):
        return str(wanted).lower() in actual.lower()
    if isinstance(actual, list | tuple | set | frozenset):
        return any(str(item).lower() == str(wanted).lower() for item in actual)
    return False


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("not a number")
    return float(value)


def _lower(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


OPERATORS: Final[dict[str, Operator]] = {
    "equals": lambda a, v: _lower(a) == _lower(v),
    "not_equals": lambda a, v: _lower(a) != _lower(v),
    "in": lambda a, v: _lower(a) in [_lower(x) for x in v],
    "not_in": lambda a, v: _lower(a) not in [_lower(x) for x in v],
    "contains": _contains,
    "not_contains": lambda a, v: not _contains(a, v),
    "matches": lambda a, v: isinstance(a, str) and fnmatch.fnmatchcase(a.lower(), str(v).lower()),
    "at_least": lambda a, v: _number(a) >= _number(v),
    "at_most": lambda a, v: _number(a) <= _number(v),
    "is_true": lambda a, _v: a is True,
    "is_false": lambda a, _v: a is False,
}
# Operators that need no value; "exists"/"missing" look at whether the field is known.
NO_VALUE: Final = frozenset({"is_true", "is_false", "exists", "missing"})
LIST_VALUE: Final = frozenset({"in", "not_in"})


@dataclass(frozen=True)
class Condition:
    field: str
    op: str
    value: Any = None

    def text(self) -> str:
        if self.op in NO_VALUE:
            return f"{self.field} {self.op.replace('_', ' ')}"
        return f"{self.field} {self.op.replace('_', ' ')} {self.value!r}"

    def evaluate(self, record: Record) -> bool | None:
        """True or False, or None when the record doesn't know the field (unknown)."""
        actual = record.get(self.field, _MISSING)
        if self.op == "exists":
            return actual is not _MISSING and actual is not None
        if self.op == "missing":
            return actual is _MISSING or actual is None
        if actual is _MISSING or actual is None:
            return None
        try:
            return bool(OPERATORS[self.op](actual, self.value))
        except (TypeError, ValueError):
            return False


def _all(conditions: Sequence[Condition], record: Record) -> bool | None:
    """AND with unknowns: False wins, then unknown, then True."""
    unknown = False
    for condition in conditions:
        result = condition.evaluate(record)
        if result is False:
            return False
        if result is None:
            unknown = True
    return None if unknown else True


# -------------------------------------------------------------------- checks


@dataclass(frozen=True)
class Case:
    name: str
    expect: Outcome
    records: tuple[Record, ...]


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    why: str
    target: str
    select: tuple[Condition, ...] = ()
    require: tuple[Condition, ...] = ()
    forbid: bool = False
    min_count: int | None = None
    controls: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    cases: tuple[Case, ...] = ()
    origin: str = ""

    @property
    def check_ref(self) -> str:
        return f"{CHECK_PREFIX}:{self.id}"

    def rule_text(self) -> str:
        scope = " and ".join(c.text() for c in self.select) or f"every {self.target[:-1]}"
        if self.forbid:
            return f"No {self.target[:-1]} where {scope}."
        parts = []
        if self.require:
            needs = " and ".join(c.text() for c in self.require)
            parts.append(f"Every {self.target[:-1]} where {scope} must have {needs}")
        if self.min_count is not None:
            parts.append(
                f"at least {self.min_count} must meet it"
                if self.require
                else f"At least {self.min_count} where {scope}"
            )
        return "; ".join(parts) + "."


@dataclass(frozen=True)
class Result:
    check: Check
    outcome: Outcome
    reason: str
    failing: tuple[str, ...] = ()  # labels of records that broke the rule
    unknown: tuple[str, ...] = ()  # labels of records whose fields weren't known


def evaluate(check: Check, records: Iterable[Record], label: str = "label") -> Result:
    """One check over one set of records."""
    selected: list[Record] = []
    unsure: list[Record] = []
    for record in records:
        hit = _all(check.select, record)
        if hit is True:
            selected.append(record)
        elif hit is None:
            unsure.append(record)

    def names(rows: Iterable[Record]) -> tuple[str, ...]:
        return tuple(sorted(str(r.get(label, "?")) for r in rows))

    if check.forbid:
        if selected:
            n = len(selected)
            return Result(check, "fail", f"{n} found that shouldn't exist.", names(selected))
        if unsure:
            return Result(
                check, "unknown", "Some records lack the data to decide.", unknown=names(unsure)
            )
        return Result(check, "pass", "None found.")

    failing: list[Record] = []
    unknown: list[Record] = list(unsure)
    meeting = 0
    for record in selected:
        ok = _all(check.require, record) if check.require else True
        if ok is True:
            meeting += 1
        elif ok is False:
            failing.append(record)
        else:
            unknown.append(record)
    if failing:
        return Result(
            check,
            "fail",
            f"{len(failing)} of {len(selected)} {'doesn' if len(failing) == 1 else 'don'}'t "
            "meet the rule.",
            names(failing),
            names(unknown),
        )
    if check.min_count is not None and meeting < check.min_count:
        if meeting + len(unknown) >= check.min_count:
            return Result(
                check,
                "unknown",
                f"{meeting} meet the rule; {check.min_count} are needed and "
                f"{len(unknown)} lack the data to decide.",
                unknown=names(unknown),
            )
        return Result(
            check,
            "fail",
            f"{meeting} meet the rule; at least {check.min_count} "
            f"{'is' if check.min_count == 1 else 'are'} needed.",
        )
    if unknown:
        return Result(
            check,
            "unknown",
            f"{meeting} meet the rule; {len(unknown)} lack the data to decide.",
            unknown=names(unknown),
        )
    return Result(
        check, "pass", f"All {meeting} meet the rule." if selected else "Nothing to check."
    )


def check_cases(checks: Sequence[Check]) -> list[str]:
    """Every case that doesn't give its expected outcome, as a sentence."""
    problems: list[str] = []
    for check in checks:
        for case in check.cases:
            got = evaluate(check, case.records).outcome
            if got != case.expect:
                problems.append(
                    f"{check.id}: case {case.name!r} gave {got}, expected {case.expect}."
                )
    return problems


# ------------------------------------------------------------------- loading


def _conditions(raw: object, where: str) -> tuple[Condition, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise CheckProblem(f"{where} must be a list of {{ field, op, value }} tables.")
    out: list[Condition] = []
    for n, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise CheckProblem(f"{where}, condition {n}: not a table.")
        name, op = str(item.get("field") or ""), str(item.get("op") or "")
        if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*", name):
            raise CheckProblem(f"{where}, condition {n}: field {name!r} isn't a field name.")
        if op not in OPERATORS and op not in NO_VALUE:
            known = ", ".join(sorted(set(OPERATORS) | NO_VALUE))
            raise CheckProblem(f"{where}, condition {n}: unknown op {op!r} (use one of {known}).")
        if op not in NO_VALUE and "value" not in item:
            raise CheckProblem(f"{where}, condition {n}: {op} needs a value.")
        value = item.get("value")
        if op in LIST_VALUE and not isinstance(value, list):
            raise CheckProblem(f"{where}, condition {n}: {op} needs a list value.")
        out.append(Condition(name, op, value))
    return tuple(out)


def parse_checks(data: Mapping[str, Any], origin: str) -> list[Check]:
    raw = data.get("check")
    if not isinstance(raw, list) or not raw:
        raise CheckProblem(f"{origin}: no [[check]] tables.")
    checks: list[Check] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise CheckProblem(f"{origin}, check {index}: not a table.")
        check_id = str(item.get("id") or "")
        if not CHECK_ID.match(check_id):
            raise CheckProblem(
                f"{origin}, check {index}: id {check_id!r} should look like CHK-ENTRA-01."
            )
        where = f"{origin}, {check_id}"
        title = " ".join(str(item.get("title") or "").split())
        why = " ".join(str(item.get("why") or "").split())
        if not title or not why:
            raise CheckProblem(f"{where}: give a title and a why.")
        target = str(item.get("target") or "")
        if target not in TARGETS:
            raise CheckProblem(f"{where}: target must be one of {', '.join(TARGETS)}.")
        forbid = item.get("forbid", False)
        min_count = item.get("min_count")
        require = _conditions(item.get("require"), f"{where}: require")
        if not isinstance(forbid, bool):
            raise CheckProblem(f"{where}: forbid must be true or false.")
        if min_count is not None and (not isinstance(min_count, int) or min_count < 1):
            raise CheckProblem(f"{where}: min_count must be a whole number of 1 or more.")
        if forbid and (require or min_count is not None):
            raise CheckProblem(f"{where}: forbid can't be combined with require or min_count.")
        if not forbid and not require and min_count is None:
            raise CheckProblem(f"{where}: say what must hold: forbid, require or min_count.")
        controls_raw = item.get("controls") or {}
        if not isinstance(controls_raw, dict) or not controls_raw:
            raise CheckProblem(f"{where}: map the check to at least one control (controls).")
        controls: dict[str, tuple[str, ...]] = {}
        for framework, refs in controls_raw.items():
            if not isinstance(refs, list) or not all(isinstance(r, str) and r for r in refs):
                raise CheckProblem(f"{where}: controls.{framework} must be a list of control IDs.")
            controls[str(framework)] = tuple(refs)
        cases: list[Case] = []
        for n, case in enumerate(item.get("case") or [], start=1):
            if not isinstance(case, dict) or case.get("expect") not in ("pass", "fail", "unknown"):
                raise CheckProblem(f"{where}, case {n}: expect must be pass, fail or unknown.")
            records = case.get("records")
            if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
                raise CheckProblem(f"{where}, case {n}: records must be a list of tables.")
            cases.append(Case(str(case.get("name") or f"case {n}"), case["expect"], tuple(records)))
        if not {c.expect for c in cases} >= {"pass", "fail"}:
            raise CheckProblem(f"{where}: give at least one passing and one failing case.")
        checks.append(
            Check(
                id=check_id,
                title=title,
                why=why,
                target=target,
                select=_conditions(item.get("select"), f"{where}: select"),
                require=require,
                forbid=forbid,
                min_count=min_count,
                controls=controls,
                cases=tuple(cases),
                origin=origin,
            )
        )
    return checks


def load_checks(directories: Sequence[Path]) -> list[Check]:
    """Every ``*.toml`` check in ``directories`` (missing ones are skipped). IDs are unique."""
    checks: list[Check] = []
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.toml")):
            if path.stat().st_size > MAX_FILE_BYTES:
                raise CheckProblem(f"{path.name}: larger than {MAX_FILE_BYTES // 1024} KB.")
            try:
                data = tomllib.loads(path.read_text(encoding="utf-8"))
            except tomllib.TOMLDecodeError as error:
                raise CheckProblem(f"{path.name}: not valid TOML ({error}).") from error
            checks.extend(parse_checks(data, path.name))
    seen: dict[str, str] = {}
    for check in checks:
        if check.id in seen:
            raise CheckProblem(
                f"{check.id} is defined in both {seen[check.id]} and {check.origin}."
            )
        seen[check.id] = check.origin
    return sorted(checks, key=lambda c: c.id)


# -------------------------------------------------------------------- output

OUTPUT_SCHEMA: Final = "adjudicator-checks/1"
# Unknown is imported as skipped: it never counts towards Satisfied.
OUTCOME_FOR_RUN: Final[dict[Outcome, str]] = {
    "pass": "pass",  # nosec B105 - an outcome word, not a password
    "fail": "fail",
    "unknown": "skipped",
}


def run_document(
    results: Sequence[Result],
    *,
    executed_at: datetime,
    tenant_guid: str | None,
    tenant_name: str,
    tenant_domain: str | None,
    snapshot_id: str,
) -> dict[str, Any]:
    """The run file ``adj checks run`` imports, in the shape the ``checks`` parser reads."""
    return {
        "schema": OUTPUT_SCHEMA,
        "executedAt": executed_at.isoformat(),
        "tenant": {"guid": tenant_guid, "name": tenant_name, "domain": tenant_domain},
        "snapshotId": snapshot_id,
        "results": [
            {
                "id": r.check.id,
                "title": r.check.title,
                "outcome": OUTCOME_FOR_RUN[r.outcome],
                "details": _details(r),
                "rule": r.check.rule_text(),
                "origin": r.check.origin,
            }
            for r in results
        ],
    }


def _details(result: Result) -> str:
    lines = [result.reason, f"Why it matters: {result.check.why}"]
    if result.failing:
        shown = ", ".join(result.failing[:MAX_FAILING_SHOWN])
        more = len(result.failing) - MAX_FAILING_SHOWN
        lines.append(
            f"Doesn't meet the rule: {shown}" + (f" and {more} more." if more > 0 else ".")
        )
    if result.unknown:
        lines.append(f"Not enough data for: {', '.join(result.unknown[:MAX_FAILING_SHOWN])}.")
    if result.outcome == "unknown":
        lines.append("Shown as skipped: unknown is never counted as passing.")
    return "\n".join(lines)
