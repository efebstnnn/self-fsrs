from datetime import datetime, timezone

from app.scheduler import schedule_review


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_new_card_good_enters_fsrs_learning_steps():
    result = schedule_review(
        fsrs_state=1, fsrs_step=0, stability=None, difficulty=None,
        due_at=NOW, last_review=None, rating=3, reviewed_at=NOW, desired_retention=0.9,
    )
    assert result.app_state == "learning"
    assert result.stability is not None
    assert result.due_at > NOW


def test_again_returns_review_card_to_relearning():
    result = schedule_review(
        fsrs_state=2, fsrs_step=None, stability=8, difficulty=5,
        due_at=NOW, last_review=NOW, rating=1, reviewed_at=NOW, desired_retention=0.9,
    )
    assert result.app_state == "learning"
    assert result.fsrs_state == 3
    assert result.due_at > NOW
