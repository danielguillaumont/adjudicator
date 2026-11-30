"""Human review staleness. Pure: no FastAPI, no database.

Ported from the original evidence-review pattern: a human decision records a
fingerprint of exactly what was reviewed. When the current fingerprint differs,
or the decision is older than its freshness window, the decision is stale and
the reasons say why. Rulings (attestations) and access-review decisions both
use this module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

ReviewStatus = Literal["current", "stale"]


@dataclass(frozen=True)
class ReviewedSnapshot:
    fingerprint: str
    reviewed_at: datetime
    freshness_days: int | None = None


@dataclass(frozen=True)
class StaleReason:
    code: Literal["fingerprint_changed", "expired"]
    message: str


@dataclass(frozen=True)
class ReviewState:
    status: ReviewStatus
    reasons: tuple[StaleReason, ...] = field(default_factory=tuple)

    @property
    def is_current(self) -> bool:
        return self.status == "current"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def review_state(
    snapshot: ReviewedSnapshot,
    current_fingerprint: str,
    *,
    now: datetime,
    change_description: str | None = None,
) -> ReviewState:
    """Decide whether a stored review still applies.

    ``change_description`` lets callers explain *what* changed in plain words,
    e.g. "MS.AAD.3.1v1 changed from pass to fail on 2026-10-02".
    """
    reasons: list[StaleReason] = []
    if snapshot.fingerprint != current_fingerprint:
        reasons.append(
            StaleReason(
                "fingerprint_changed",
                change_description or "The evidence changed after this review.",
            )
        )
    if snapshot.freshness_days is not None:
        expires = _aware(snapshot.reviewed_at) + timedelta(days=snapshot.freshness_days)
        if _aware(now) >= expires:
            reasons.append(
                StaleReason(
                    "expired",
                    f"Older than its {snapshot.freshness_days}-day freshness window "
                    f"(expired {expires.date().isoformat()}).",
                )
            )
    return ReviewState("stale" if reasons else "current", tuple(reasons))
