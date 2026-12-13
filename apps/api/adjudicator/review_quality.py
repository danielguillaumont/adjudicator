"""Review-quality evidence (v4 M5): how decisions were made, not only what they were.

Pure. Works on the ``review.decided`` events of one campaign (from the ledger),
grouped by who decided. It reports pace, share kept, bulk use and named flags,
and a **rubber-stamp** flag with the rules that fired. It's evidence and a
prompt to look, never an automatic consequence: nothing here changes a decision.
Rules and thresholds: docs/review-quality.md and ADR 0033.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from statistics import median
from typing import Any, Final

MIN_ITEMS: Final = 20  # flags need enough decisions to mean anything
FAST_SECONDS: Final = 5.0  # median gap between one-at-a-time decisions in the app
BULK_SHARE: Final = 0.8
STREAK_REVIEWS: Final = 3  # "kept by the same reviewer N reviews running"


@dataclass(frozen=True)
class Decision:
    item_id: str
    actor: str
    at: datetime
    decision: str  # keep | revoke | needs_info
    via: str  # app | sheet
    bulk: bool
    risk_level: str | None = None  # high | elevated | routine, frozen with the item


@dataclass(frozen=True)
class Flag:
    code: str
    text: str


@dataclass(frozen=True)
class ReviewerQuality:
    actor: str
    decisions: int
    items: int
    kept: int
    revoked: int
    needs_info: int
    in_bulk: int
    by_sheet: int
    median_seconds: float | None  # between one-at-a-time app decisions; None if too few
    flags: tuple[Flag, ...] = ()
    rubber_stamp: bool = False

    @property
    def kept_share(self) -> float:
        final = self.kept + self.revoked
        return self.kept / final if final else 0.0

    def to_json(self) -> dict[str, Any]:
        return {
            "actor": self.actor,
            "decisions": self.decisions,
            "items": self.items,
            "kept": self.kept,
            "revoked": self.revoked,
            "needsInfo": self.needs_info,
            "inBulk": self.in_bulk,
            "bySheet": self.by_sheet,
            # Whole milliseconds: canonical JSON has no floats.
            "medianMsBetweenDecisions": (
                round(self.median_seconds * 1000) if self.median_seconds is not None else None
            ),
            "flags": [{"code": f.code, "text": f.text} for f in self.flags],
            "rubberStamp": self.rubber_stamp,
        }


def _final(decisions: Sequence[Decision]) -> dict[str, Decision]:
    """The last decision per item (a reviewer can change their mind)."""
    out: dict[str, Decision] = {}
    for d in sorted(decisions, key=lambda d: d.at):
        out[d.item_id] = d
    return out


def assess_reviewer(actor: str, decisions: Sequence[Decision]) -> ReviewerQuality:
    ordered = sorted(decisions, key=lambda d: d.at)
    final = _final(ordered)
    kept = sum(1 for d in final.values() if d.decision == "keep")
    revoked = sum(1 for d in final.values() if d.decision == "revoke")
    needs = sum(1 for d in final.values() if d.decision == "needs_info")
    in_bulk = sum(1 for d in ordered if d.bulk)
    by_sheet = sum(1 for d in ordered if d.via == "sheet")
    singles = [d for d in ordered if d.via == "app" and not d.bulk]
    gaps = [(b.at - a.at).total_seconds() for a, b in pairwise(singles)]
    med = median(gaps) if len(gaps) >= MIN_ITEMS - 1 else None

    flags: list[Flag] = []
    enough = len(final) >= MIN_ITEMS
    all_kept = enough and kept == len(final)
    if all_kept:
        flags.append(Flag("all_kept", f"Kept all {len(final)} items, revoked none."))
    fast = med is not None and med < FAST_SECONDS
    if fast:
        flags.append(
            Flag(
                "fast",
                f"Half the one-at-a-time decisions came within {med:.1f} seconds "
                "of the previous one.",
            )
        )
    mostly_bulk = enough and in_bulk >= BULK_SHARE * len(ordered)
    if mostly_bulk:
        flags.append(
            Flag("mostly_bulk", f"{in_bulk} of {len(ordered)} decisions were bulk actions.")
        )
    risky_bulk = [
        d for d in final.values() if d.decision == "keep" and d.bulk and d.risk_level == "high"
    ]
    if risky_bulk:
        flags.append(
            Flag(
                "high_risk_kept_in_bulk",
                f"{len(risky_bulk)} high-risk item{'s' if len(risky_bulk) != 1 else ''} "
                "kept in a bulk action.",
            )
        )
    rubber = all_kept and (fast or mostly_bulk)
    return ReviewerQuality(
        actor=actor,
        decisions=len(ordered),
        items=len(final),
        kept=kept,
        revoked=revoked,
        needs_info=needs,
        in_bulk=in_bulk,
        by_sheet=by_sheet,
        median_seconds=med,
        flags=tuple(flags),
        rubber_stamp=rubber,
    )


def assess_campaign(decisions: Iterable[Decision]) -> list[ReviewerQuality]:
    by_actor: dict[str, list[Decision]] = {}
    for d in decisions:
        by_actor.setdefault(d.actor, []).append(d)
    return [assess_reviewer(a, by_actor[a]) for a in sorted(by_actor)]


# ------------------------------------------------------------------ history


@dataclass(frozen=True)
class PastDecision:
    """A grant's final decision in one completed review, oldest reviews first."""

    completed_at: datetime
    decided_by: str
    decision: str


@dataclass(frozen=True)
class Streak:
    reviews: int
    actor: str

    def text(self) -> str:
        return f"Kept by the same reviewer {self.reviews} reviews running."


def keep_streak(history: Sequence[PastDecision], current: PastDecision | None) -> Streak | None:
    """How many reviews in a row, ending with ``current``, the same person kept this grant."""
    chain = [*history, current] if current is not None else list(history)
    chain = sorted(chain, key=lambda p: p.completed_at)
    if not chain or chain[-1].decision != "keep":
        return None
    actor = chain[-1].decided_by
    count = 0
    for past in reversed(chain):
        if past.decision != "keep" or past.decided_by != actor:
            break
        count += 1
    return Streak(count, actor) if count >= STREAK_REVIEWS else None


@dataclass
class CampaignQuality:
    reviewers: list[ReviewerQuality] = field(default_factory=list)
    streaks: Mapping[str, Streak] = field(default_factory=dict)  # item id -> streak

    def to_json(self) -> dict[str, Any]:
        return {
            "rules": {
                "minItems": MIN_ITEMS,
                "fastMs": round(FAST_SECONDS * 1000),
                "bulkSharePercent": round(BULK_SHARE * 100),
                "streakReviews": STREAK_REVIEWS,
            },
            "reviewers": [r.to_json() for r in self.reviewers],
            "rubberStamps": [r.actor for r in self.reviewers if r.rubber_stamp],
            "streaks": {
                item: {"reviews": s.reviews, "text": s.text()}
                for item, s in sorted(self.streaks.items())
            },
        }
