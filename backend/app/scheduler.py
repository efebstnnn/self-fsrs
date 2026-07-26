"""FSRS scheduling adapter used by the server as the canonical scheduler."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fsrs import Card as FsrsCard
from fsrs import Rating as FsrsRating
from fsrs import Scheduler, State


DEFAULT_WEIGHTS = (
    0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194,
    0.001, 1.8722, 0.1666, 0.796, 1.4835, 0.0614, 0.2629,
    1.6483, 0.6014, 1.8729, 0.5425, 0.0912, 0.0658, 0.1542,
)


@dataclass
class FsrsCardState:
    fsrs_state: int
    fsrs_step: int | None
    stability: float | None
    difficulty: float | None
    due_at: datetime
    last_review: datetime | None
    app_state: str
    interval_days: float
    scheduled_days: float


def utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def scheduler_for(retention: float, parameters: list[float] | tuple[float, ...] | None = None) -> Scheduler:
    return Scheduler(
        parameters=parameters or DEFAULT_WEIGHTS,
        desired_retention=retention,
        learning_steps=(timedelta(minutes=1), timedelta(minutes=10)),
        relearning_steps=(timedelta(minutes=10),),
        maximum_interval=36500,
        enable_fuzzing=False,
    )


def card_from_values(
    *, fsrs_state: int, fsrs_step: int | None, stability: float | None,
    difficulty: float | None, due_at: datetime, last_review: datetime | None,
) -> FsrsCard:
    return FsrsCard(
        state=State(fsrs_state),
        step=fsrs_step,
        stability=stability,
        difficulty=difficulty,
        due=utc(due_at),
        last_review=utc(last_review),
    )


def state_to_app(state: State) -> str:
    return "review" if state == State.Review else "learning"


def schedule_review(
    *, fsrs_state: int, fsrs_step: int | None, stability: float | None,
    difficulty: float | None, due_at: datetime, last_review: datetime | None,
    rating: int, reviewed_at: datetime, desired_retention: float,
    parameters: list[float] | tuple[float, ...] | None = None,
) -> FsrsCardState:
    """Schedule one answer with FSRS 6 and return serializable card fields."""
    reviewed_at = utc(reviewed_at)
    card = card_from_values(
        fsrs_state=fsrs_state,
        fsrs_step=fsrs_step,
        stability=stability,
        difficulty=difficulty,
        due_at=due_at,
        last_review=last_review,
    )
    next_card, _ = scheduler_for(desired_retention, parameters).review_card(card, FsrsRating(rating), reviewed_at)
    due = utc(next_card.due)
    interval_days = max(0, (due - reviewed_at).total_seconds() / 86400)
    return FsrsCardState(
        fsrs_state=int(next_card.state),
        fsrs_step=next_card.step,
        stability=next_card.stability,
        difficulty=next_card.difficulty,
        due_at=due,
        last_review=utc(next_card.last_review),
        app_state=state_to_app(next_card.state),
        interval_days=interval_days,
        scheduled_days=round(interval_days, 5),
    )
