from datetime import datetime, timezone

from app.scheduler import schedule_review


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_new_card_good_is_due_tomorrow():
    result = schedule_review(state="new", interval_days=0, reps=0, lapses=0, rating=3, reviewed_at=NOW)
    assert result.state == "review"
    assert result.interval_days == 1
    assert result.due_at.isoformat() == "2026-01-02T00:00:00+00:00"


def test_again_returns_card_to_learning():
    result = schedule_review(state="review", interval_days=8, reps=4, lapses=1, rating=1, reviewed_at=NOW)
    assert result.state == "learning"
    assert result.lapses == 2
    assert result.due_at.isoformat() == "2026-01-01T00:10:00+00:00"

