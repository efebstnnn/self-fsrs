from datetime import datetime, timezone

from app.content import csv_candidates, media_markdown
from app.scheduler import schedule_review


def test_csv_header_is_not_imported_as_a_card() -> None:
    preview = csv_candidates(b"front,back\nhello,merhaba\n")
    assert preview["delimiter"] == ","
    assert preview["cards"] == [{"front": "hello", "back": "merhaba", "raw": ["hello", "merhaba"]}]


def test_only_known_apkg_attachments_become_internal_media_urls() -> None:
    value = "<img src=\"picture.png\"> [sound:voice.mp3] [sound:unknown.mp3]"
    result = media_markdown(value, {"picture.png": "image-id", "voice.mp3": "audio-id"})
    assert "media://image-id" in result
    assert "[sound:media://audio-id]" in result
    assert "unknown.mp3" not in result


def test_fsrs_review_returns_a_future_due_date() -> None:
    reviewed = datetime(2026, 7, 26, 10, 0, tzinfo=timezone.utc)
    result = schedule_review(
        fsrs_state=1, fsrs_step=0, stability=None, difficulty=None,
        due_at=reviewed, last_review=None, rating=3, reviewed_at=reviewed,
        desired_retention=0.9,
    )
    assert result.due_at >= reviewed
    assert result.app_state in {"learning", "review"}
