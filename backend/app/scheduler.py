"""A small, deterministic temporary scheduler.

It deliberately uses a simple interval model instead of claiming to be FSRS.
The same rules are mirrored in the PWA so reviews scheduled offline are usable
immediately; the API recalculates them during sync and remains authoritative.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import floor


@dataclass
class Schedule:
    due_at: datetime
    state: str
    interval_days: float
    reps: int
    lapses: int


def schedule_review(
    *, state: str, interval_days: float, reps: int, lapses: int, rating: int, reviewed_at: datetime
) -> Schedule:
    if rating not in (1, 2, 3, 4):
        raise ValueError("rating must be 1 (Again), 2 (Hard), 3 (Good), or 4 (Easy)")
    reviewed_at = reviewed_at.astimezone(timezone.utc)

    if rating == 1:
        return Schedule(reviewed_at + timedelta(minutes=10), "learning", 0, reps + 1, lapses + 1)

    if state == "new":
        if rating == 2:
            return Schedule(reviewed_at + timedelta(minutes=15), "learning", 0, reps + 1, lapses)
        initial_days = 1 if rating == 3 else 4
        return Schedule(reviewed_at + timedelta(days=initial_days), "review", initial_days, reps + 1, lapses)

    if state == "learning" and interval_days < 1:
        if rating == 2:
            return Schedule(reviewed_at + timedelta(hours=12), "learning", 0.5, reps + 1, lapses)
        initial_days = 1 if rating == 3 else 3
        return Schedule(reviewed_at + timedelta(days=initial_days), "review", initial_days, reps + 1, lapses)

    factor = 1.25 if rating == 2 else 2.4 if rating == 3 else 3.6
    # Match JavaScript Math.round so offline and server calculations agree.
    next_interval = max(1, floor(max(1, interval_days) * factor + 0.5))
    return Schedule(
        reviewed_at + timedelta(days=next_interval),
        "review",
        next_interval,
        reps + 1,
        lapses,
    )
