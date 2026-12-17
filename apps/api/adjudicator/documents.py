"""Policy documents with review cadences (v5 M4). Pure.

A policy document (an information security policy, an access control standard) has an
owner, a version and a review cadence. It's attached to controls as evidence. When the
next review date passes, the document is **Overdue** and the controls it supports go
Stale with the reason, like any other evidence past its window (docs/documents.md,
ADR 0038). Reviews are ledgered rulings on the document; nothing here touches the
database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal

DocumentState = Literal["current", "due_soon", "overdue"]
STATE_LABELS: Final[dict[str, str]] = {
    "current": "Current",
    "due_soon": "Due soon",
    "overdue": "Overdue",
}
DUE_SOON_DAYS: Final = 30
MIN_CADENCE_DAYS: Final = 30
MAX_CADENCE_DAYS: Final = 1095
CADENCES: Final[dict[str, int]] = {
    "monthly": 30,
    "quarterly": 91,
    "twice a year": 182,
    "annually": 365,
    "every two years": 730,
}
MAX_TITLE: Final = 200
MAX_OWNER: Final = 200
MAX_VERSION: Final = 40
MAX_LOCATION: Final = 500
MAX_NOTE: Final = 2000


class DocumentProblem(ValueError):
    """A specific, user-facing reason a document or review is refused."""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def cadence_words(days: int) -> str:
    """ "annually", or "every 120 days" for a cadence without a name."""
    for name, value in CADENCES.items():
        if value == days:
            return name
    return f"every {days} days"


def parse_cadence(value: str | int) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        days = value
    elif isinstance(value, str) and value.strip().lower() in CADENCES:
        days = CADENCES[value.strip().lower()]
    elif isinstance(value, str) and value.strip().isdigit():
        days = int(value.strip())
    else:
        names = ", ".join(CADENCES)
        raise DocumentProblem(f"Give the review cadence as days or one of: {names}.")
    if not MIN_CADENCE_DAYS <= days <= MAX_CADENCE_DAYS:
        raise DocumentProblem(
            f"A review cadence is between {MIN_CADENCE_DAYS} and {MAX_CADENCE_DAYS} days."
        )
    return days


def clean(value: str, *, what: str, limit: int, required: bool = True) -> str:
    text = " ".join(value.split()) if what != "A note" else value.strip()
    if required and not text:
        raise DocumentProblem(f"{what} is needed.")
    if len(text) > limit:
        raise DocumentProblem(f"{what} must be at most {limit} characters.")
    return text


@dataclass(frozen=True)
class ReviewState:
    """Where a document stands at a point in time."""

    state: DocumentState
    last_reviewed: datetime
    next_review: datetime
    reason: str

    @property
    def label(self) -> str:
        return STATE_LABELS[self.state]


def review_state(last_reviewed: datetime, cadence_days: int, at: datetime) -> ReviewState:
    last = _aware(last_reviewed)
    due = last + timedelta(days=cadence_days)
    now = _aware(at)
    day = due.strftime("%Y-%m-%d")
    if due <= now:
        return ReviewState("overdue", last, due, f"was due for review on {day}")
    if due - now <= timedelta(days=DUE_SOON_DAYS):
        return ReviewState("due_soon", last, due, f"is due for review on {day}")
    return ReviewState("current", last, due, f"next review by {day}")
