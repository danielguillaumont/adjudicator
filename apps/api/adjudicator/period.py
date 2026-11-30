"""Reporting periods: whole UTC days, first to last inclusive. Pure: no database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Final

MAX_PERIOD_DAYS: Final = 400


class PeriodProblem(ValueError):
    """A period that can't be used, with a message that says how to fix it."""


@dataclass(frozen=True)
class Period:
    """Whole UTC days, ``start`` to ``end`` inclusive."""

    start: date
    end: date

    @property
    def start_at(self) -> datetime:
        return datetime.combine(self.start, time.min, tzinfo=UTC)

    @property
    def end_at(self) -> datetime:
        """Exclusive: midnight after the last day."""
        return datetime.combine(self.end + timedelta(days=1), time.min, tzinfo=UTC)

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def each_day(self) -> list[date]:
        return [self.start + timedelta(days=n) for n in range(self.days)]


def parse_period(
    start: str | date,
    end: str | date,
    *,
    today: date,
    max_days: int = MAX_PERIOD_DAYS,
    too_long_hint: str = "Choose a shorter period.",
) -> Period:
    def as_date(value: str | date, what: str) -> date:
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise PeriodProblem(
                f"The {what} date must look like 2026-09-01, not {value!r}."
            ) from None

    period = Period(as_date(start, "start"), as_date(end, "end"))
    if period.start > period.end:
        raise PeriodProblem("The period starts after it ends. Swap the dates.")
    if period.end > today:
        raise PeriodProblem(
            f"The period ends in the future ({period.end}). End it on or before {today}."
        )
    if period.days > max_days:
        raise PeriodProblem(
            f"The period is {period.days} days; at most {max_days} are allowed. {too_long_hint}"
        )
    return period
