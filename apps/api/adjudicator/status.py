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

Status = Literal["excepted", "failing", "partial", "satisfied", "no_evidence"]

STATUS_LABELS: Final[dict[str, str]] = {
    "excepted": "Excepted",
    "failing": "Failing",
    "partial": "Partial",
    "satisfied": "Satisfied",
    "no_evidence": "No evidence",
}
# Worst first: the order a docket navigator lists them in.
STATUS_ORDER: Final[tuple[Status, ...]] = (
    "failing",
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
OPTIONAL_SOURCES: Final[dict[str, str]] = {"prowler:": "prowler", "tcm:": "tcm"}


def relevant_checks(check_refs: Sequence[str], collected_tools: Iterable[str]) -> list[str]:
    """``check_refs`` without checks from optional sources the tenant hasn't collected from.

    When every mapped check is from such a source, all are kept, so the control reads
    "No results yet" instead of "No approved check mapping".
    """
    seen = set(collected_tools)
    kept = [
        ref
        for ref in check_refs
        if all(not ref.startswith(p) or tool in seen for p, tool in OPTIONAL_SOURCES.items())
    ]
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


@dataclass(frozen=True)
class ManualEvidence:
    sha256: str
    title: str
    collected_at: datetime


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
) -> ControlStatus:
    """Status of one control for one tenant at ``at`` (approved mappings only).

    ``checks`` holds one entry per approved mapped check, with its latest result
    at or before ``at`` (or no result). ``exception`` is passed only when one is
    active at ``at``.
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

    if exception is not None:
        reason = f"Exception owned by {exception.owner_name} until {_day(exception.expires_at)}."
        return ControlStatus("excepted", bool(old), (reason,), stale_reasons)

    failed = [c for c in with_result if c.outcome == "fail"]
    if failed:
        reasons = tuple(
            f"{_short(c.check_ref)} failed"
            + (f" in the run on {_day(c.executed_at)}." if c.executed_at else ".")
            for c in failed
        )
        return ControlStatus("failing", bool(old), reasons, stale_reasons)

    if not with_result:
        if manual:
            reasons = (
                f"Only manual evidence ({len(manual)} file{'s' if len(manual) != 1 else ''}); "
                "no check results.",
            )
            return ControlStatus("partial", False, reasons, ())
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
        return ControlStatus("partial", bool(old), tuple(reasons_list), stale_reasons)

    count = len(with_result)
    reason = (
        f"All {count} mapped checks passed or were not applicable."
        if count != 1
        else f"{_short(with_result[0].check_ref)} passed or was not applicable."
    )
    return ControlStatus("satisfied", bool(old), (reason,), stale_reasons)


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
