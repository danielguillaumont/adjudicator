"""Control status and ruling evidence fingerprints. Pure: no FastAPI, no database.

The rules are documented in ``docs/statuses.md`` and BUILD_PLAN.md §4. A status
is always a name plus the reasons for it, never a score.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final, Literal

Status = Literal["excepted", "failing", "conflicting", "partial", "satisfied", "no_evidence"]

STATUS_LABELS: Final[dict[str, str]] = {
    "excepted": "Excepted",
    "failing": "Failing",
    "conflicting": "Conflicting",
    "partial": "Partial",
    "satisfied": "Satisfied",
    "no_evidence": "No evidence",
}
# Worst first: the order a docket navigator lists them in.
STATUS_ORDER: Final[tuple[Status, ...]] = (
    "failing",
    "conflicting",
    "partial",
    "no_evidence",
    "excepted",
    "satisfied",
)

PASSING: Final = frozenset({"pass", "not_applicable"})
NEEDS_ATTENTION: Final = frozenset({"warn", "manual", "error"})
# A skipped check produced no evidence either way.
NO_RESULT: Final = frozenset({"skipped"})

# Sources a tenant may not use. Their mapped checks count towards a control only once
# the tenant has collected from that source (docs/statuses.md, "Optional sources").
OPTIONAL_SOURCES: Final[dict[str, str]] = {
    "prowler:": "prowler",
    "tcm:": "tcm",
    "custom:": "checks",  # custom checks (v5) count once `adj checks run` has run
}


def relevant_checks(
    check_refs: Sequence[str],
    collected_tools: Iterable[str],
    reported: Iterable[str] | None = None,
) -> list[str]:
    """``check_refs`` without optional-source checks the tenant isn't held to.

    An optional-source check counts once the tenant has collected from that source and,
    when ``reported`` is given, once that check has reported a result for the tenant: a
    TCM resource type nobody baselines, or a Prowler check outside the scan, is not
    missing evidence. When nothing is left, all are kept, so the control reads "No
    results yet" instead of "No approved check mapping".
    """
    seen = set(collected_tools)
    has_result = None if reported is None else set(reported)

    def counts(ref: str) -> bool:
        for prefix, tool in OPTIONAL_SOURCES.items():
            if ref.startswith(prefix):
                return tool in seen and (has_result is None or ref in has_result)
        return True

    kept = [ref for ref in check_refs if counts(ref)]
    return kept if kept else list(check_refs)


OUTCOME_WORDS: Final[dict[str, str]] = {
    "pass": "passed",  # nosec B105 - an outcome word, not a password
    "fail": "failed",
    "warn": "raised a warning",
    "manual": "needs a manual check",
    "error": "errored",
    "not_applicable": "was not applicable",
    "skipped": "was skipped",
}


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _day(value: datetime) -> str:
    return _aware(value).astimezone(UTC).date().isoformat()


@dataclass(frozen=True)
class CheckEvidence:
    """The latest result (as of the status time) of one approved, mapped check."""

    check_ref: str
    outcome: str | None = None
    executed_at: datetime | None = None
    result_id: str | None = None

    @property
    def has_result(self) -> bool:
        return self.outcome is not None and self.outcome not in NO_RESULT


def check_tool(check_ref: str) -> str:
    """The collection tool a check comes from, by its prefix."""
    prefix = check_ref.split(":", 1)[0]
    return {"scuba": "scubagear", "custom": "checks"}.get(prefix, prefix)


TOOL_NAMES: Final[dict[str, str]] = {
    "maester": "Maester",
    "scubagear": "ScubaGear",
    "prowler": "Prowler",
    "tcm": "Microsoft TCM",
    "checks": "Custom checks",
}


@dataclass(frozen=True)
class WitnessGroup:
    """Checks from different tools that test the same setting (catalogs/witnesses/)."""

    key: str
    title: str
    checks: tuple[str, ...]
    note: str | None = None


@dataclass(frozen=True)
class Disagreement:
    """Fresh results in one witness group that disagree: some tools fail, others pass."""

    group: WitnessGroup
    failing: tuple[CheckEvidence, ...]
    passing: tuple[CheckEvidence, ...]

    def describe(self) -> str:
        def side(items: tuple[CheckEvidence, ...], word: str) -> str:
            parts = [
                f"{TOOL_NAMES.get(check_tool(e.check_ref), check_tool(e.check_ref))} "
                f"{_short(e.check_ref)} {word}"
                + (f" on {_day(e.executed_at)}" if e.executed_at else "")
                for e in items
            ]
            return ", ".join(parts)

        return (
            f"Sources disagree on “{self.group.title}”: {side(self.failing, 'failed')}; "
            f"{side(self.passing, 'passed')}."
        )


def find_disagreement(
    group: WitnessGroup,
    evidence: Mapping[str, CheckEvidence],
    *,
    at: datetime,
    freshness_days: int,
) -> Disagreement | None:
    """Do fresh results in ``group`` disagree? Pure.

    Only results inside the freshness window count, so a stale pass never contradicts
    a fresh fail. Each tool gives one verdict: fail if any of its checks in the group
    failed, pass if all passed or were not applicable, and nothing otherwise (a warning,
    a manual check or an error neither agrees nor disagrees).
    """
    cutoff = _aware(at) - timedelta(days=freshness_days)
    fresh = [
        e
        for ref in group.checks
        if (e := evidence.get(ref)) is not None
        and e.has_result
        and e.executed_at is not None
        and cutoff <= _aware(e.executed_at) <= _aware(at)
    ]
    by_tool: dict[str, list[CheckEvidence]] = {}
    for e in fresh:
        by_tool.setdefault(check_tool(e.check_ref), []).append(e)
    failing_tools = {t for t, items in by_tool.items() if any(e.outcome == "fail" for e in items)}
    passing_tools = {t for t, items in by_tool.items() if all(e.outcome in PASSING for e in items)}
    if not failing_tools or not passing_tools:
        return None
    return Disagreement(
        group,
        failing=tuple(
            e for e in fresh if check_tool(e.check_ref) in failing_tools and e.outcome == "fail"
        ),
        passing=tuple(e for e in fresh if check_tool(e.check_ref) in passing_tools),
    )


def control_disagreements(
    mapped: Sequence[CheckEvidence],
    groups_by_check: Mapping[str, Sequence[WitnessGroup]],
    evidence: Mapping[str, CheckEvidence],
    *,
    at: datetime,
    freshness_days: int,
) -> list[Disagreement]:
    """Disagreements in every witness group that one of the control's mapped checks,
    with a fresh result, belongs to. ``evidence`` holds the latest result of every
    check in those groups, mapped to the control or not.
    """
    cutoff = _aware(at) - timedelta(days=freshness_days)
    seen: set[str] = set()
    found: list[Disagreement] = []
    for e in sorted(mapped, key=lambda c: c.check_ref):
        if not (e.has_result and e.executed_at is not None and _aware(e.executed_at) >= cutoff):
            continue
        for group in groups_by_check.get(e.check_ref, ()):
            if group.key in seen:
                continue
            seen.add(group.key)
            d = find_disagreement(group, evidence, at=at, freshness_days=freshness_days)
            if d is not None:
                found.append(d)
    return found


@dataclass(frozen=True)
class ManualEvidence:
    sha256: str
    title: str
    collected_at: datetime
    # A policy document's next review date (v5 M4): past it, the evidence is stale.
    review_due: datetime | None = None


@dataclass(frozen=True)
class ActiveException:
    expires_at: datetime
    owner_name: str


@dataclass(frozen=True)
class ControlStatus:
    status: Status
    stale: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)
    stale_reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        return STATUS_LABELS[self.status]


def _short(check_ref: str) -> str:
    return check_ref.split(":", 1)[-1]


def _list(refs: Sequence[str], limit: int = 3) -> str:
    names = [_short(r) for r in refs]
    if len(names) <= limit:
        return ", ".join(names)
    return f"{', '.join(names[:limit])} and {len(names) - limit} more"


def compute_status(
    checks: Iterable[CheckEvidence],
    *,
    at: datetime,
    freshness_days: int,
    manual: Sequence[ManualEvidence] = (),
    exception: ActiveException | None = None,
    disagreements: Sequence[Disagreement] = (),
) -> ControlStatus:
    """Status of one control for one tenant at ``at`` (approved mappings only).

    ``checks`` holds one entry per approved mapped check, with its latest result
    at or before ``at`` (or no result). ``exception`` is passed only when one is
    active at ``at``. ``disagreements`` are the witness disagreements for the
    control (``control_disagreements``).

    Precedence (docs/statuses.md): Excepted, then Failing when a check failed and no
    other source contradicts that failure, then Conflicting, then the rest.
    """
    if freshness_days <= 0:
        raise ValueError("freshness_days must be positive.")
    at = _aware(at)
    items = sorted(checks, key=lambda c: c.check_ref)
    with_result = [c for c in items if c.has_result]
    missing = [c for c in items if not c.has_result]

    # Stale overlay: any mapped check whose latest result is older than the window.
    cutoff = at - timedelta(days=freshness_days)
    old = [c for c in with_result if c.executed_at is not None and _aware(c.executed_at) < cutoff]
    stale_reasons: tuple[str, ...] = ()
    if old:
        oldest = min(_aware(c.executed_at) for c in old if c.executed_at is not None)
        stale_reasons = (
            f"Latest result for {_list([c.check_ref for c in old])} is older than "
            f"{freshness_days} days (oldest from {_day(oldest)}).",
        )

    overdue = sorted(
        (m for m in manual if m.review_due is not None and _aware(m.review_due) <= at),
        key=lambda m: m.title,
    )
    stale_reasons += tuple(
        f"Policy document “{m.title}” was due for review on {_day(m.review_due)}."
        for m in overdue
        if m.review_due is not None
    )
    is_stale = bool(old) or bool(overdue)

    if exception is not None:
        reason = f"Exception owned by {exception.owner_name} until {_day(exception.expires_at)}."
        return ControlStatus("excepted", is_stale, (reason,), stale_reasons)

    failed = [c for c in with_result if c.outcome == "fail"]
    contradicted = {e.check_ref for d in disagreements for e in d.failing}
    if failed and any(c.check_ref not in contradicted for c in failed):
        reasons = tuple(
            f"{_short(c.check_ref)} failed"
            + (f" in the run on {_day(c.executed_at)}." if c.executed_at else ".")
            for c in failed
        )
        # A disagreement never hides behind a failure: say so alongside it.
        reasons += tuple(d.describe() for d in disagreements)
        return ControlStatus("failing", is_stale, reasons, stale_reasons)

    if disagreements:
        reasons = (
            *(d.describe() for d in disagreements),
            "Neither result takes precedence: compare both runs.",
        )
        return ControlStatus("conflicting", is_stale, reasons, stale_reasons)

    if not with_result:
        if manual:
            reasons = (
                f"Only manual evidence ({len(manual)} file{'s' if len(manual) != 1 else ''}); "
                "no check results.",
            )
            return ControlStatus("partial", is_stale, reasons, stale_reasons)
        if not items:
            reason = "No approved check mapping and no manual evidence."
        else:
            reason = f"No results yet for {_list([c.check_ref for c in items])}."
        return ControlStatus("no_evidence", False, (reason,), ())

    attention = [c for c in with_result if c.outcome in NEEDS_ATTENTION]
    if attention or missing:
        reasons_list = [
            f"{_short(c.check_ref)} {OUTCOME_WORDS[c.outcome or 'error']}"
            + (f" on {_day(c.executed_at)}." if c.executed_at else ".")
            for c in attention
        ]
        if missing:
            reasons_list.append(f"No result yet for {_list([c.check_ref for c in missing])}.")
        return ControlStatus("partial", is_stale, tuple(reasons_list), stale_reasons)

    count = len(with_result)
    reason = (
        f"All {count} mapped checks passed or were not applicable."
        if count != 1
        else f"{_short(with_result[0].check_ref)} passed or was not applicable."
    )
    return ControlStatus("satisfied", is_stale, (reason,), stale_reasons)


# ------------------------------------------------------------ fingerprints


@dataclass(frozen=True)
class FingerprintedEvidence:
    fingerprint: str
    snapshot: list[dict[str, str | None]]


def evidence_fingerprint(
    checks: Iterable[CheckEvidence], manual: Iterable[ManualEvidence] = ()
) -> FingerprintedEvidence:
    """What a ruling was based on (ADR 0008).

    The hash covers each mapped check's latest *outcome* and the hashes of the
    manual evidence. Result IDs and times are kept in the snapshot so staleness
    can say what changed, but a new run with the same outcome does not make a
    ruling stale.
    """
    snapshot: list[dict[str, str | None]] = []
    material: list[list[str]] = []
    for c in sorted(checks, key=lambda c: c.check_ref):
        outcome = c.outcome if c.has_result else None
        snapshot.append(
            {
                "kind": "check",
                "checkRef": c.check_ref,
                "outcome": outcome,
                "resultId": c.result_id if outcome else None,
                "executedAt": _aware(c.executed_at).isoformat()
                if (outcome and c.executed_at)
                else None,
            }
        )
        material.append(["check", c.check_ref, outcome or "none"])
    for m in sorted(manual, key=lambda m: m.sha256):
        snapshot.append({"kind": "document", "sha256": m.sha256, "title": m.title})
        material.append(["document", m.sha256])
    canonical = json.dumps(sorted(material), separators=(",", ":"), ensure_ascii=True)
    return FingerprintedEvidence(hashlib.sha256(canonical.encode()).hexdigest(), snapshot)


def outcome_since(history: Sequence[tuple[str, datetime]]) -> datetime | None:
    """When the latest outcome began: the oldest result in the newest unbroken run of it.

    ``history`` is (outcome, executed_at), newest first. A check that failed on
    1 October and again on 2 October has been failing since 1 October.
    """
    if not history:
        return None
    current, since = history[0]
    for outcome, executed_at in history[1:]:
        if outcome != current:
            break
        since = executed_at
    return since


def describe_changes(
    before: Sequence[dict[str, str | None]],
    after: Sequence[dict[str, str | None]],
    since: Mapping[str, datetime] | None = None,
) -> str | None:
    """Plain words for what changed between two snapshots, or None if nothing did.

    ``since`` maps a check to when its current outcome began (see
    ``outcome_since``); without it, a change is dated by the latest result.
    """
    old_checks = {s["checkRef"]: s for s in before if s.get("kind") == "check"}
    new_checks = {s["checkRef"]: s for s in after if s.get("kind") == "check"}
    old_docs = {s["sha256"]: s for s in before if s.get("kind") == "document"}
    new_docs = {s["sha256"]: s for s in after if s.get("kind") == "document"}
    changes: list[str] = []
    for ref in sorted(set(old_checks) | set(new_checks), key=lambda r: r or ""):
        name = _short(ref or "")
        was, now = old_checks.get(ref), new_checks.get(ref)
        if was is None:
            changes.append(f"{name} was mapped to this control after the ruling")
            continue
        if now is None:
            changes.append(f"{name} is no longer mapped to this control")
            continue
        if was.get("outcome") != now.get("outcome"):
            before_word = was.get("outcome") or "no result"
            after_word = now.get("outcome") or "no result"
            began = (since or {}).get(ref or "")
            when = _aware(began).date().isoformat() if began else now.get("executedAt")
            suffix = f" on {when[:10]}" if when else ""
            changes.append(f"{name} changed from {before_word} to {after_word}{suffix}")
    for sha in sorted(set(new_docs) - set(old_docs), key=lambda s: s or ""):
        changes.append(f"manual evidence “{new_docs[sha].get('title')}” was added")
    for sha in sorted(set(old_docs) - set(new_docs), key=lambda s: s or ""):
        changes.append(f"manual evidence “{old_docs[sha].get('title')}” is no longer attached")
    if not changes:
        return None
    text = "; ".join(changes)
    return text[0].upper() + text[1:] + "."
