"""Working-day math for the project reply window."""

from __future__ import annotations

from datetime import date, timedelta


def add_working_days(start: date, days: int, weekend_days: tuple[int, ...] = (5, 6)) -> date:
    """Date that is `days` working days after `start`. The start day itself isn't counted."""
    if days < 0:
        raise ValueError("days must be 0 or more")
    if len(set(weekend_days)) >= 7:
        raise ValueError("at least one day of the week must be a working day")
    current = start
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() not in weekend_days:
            added += 1
    return current


def reply_window_open(deadline: date | None, today: date) -> bool:
    """True while the project can still reply (deadline day included)."""
    return deadline is not None and today <= deadline
