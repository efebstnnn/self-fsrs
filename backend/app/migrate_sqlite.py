"""One-way, non-destructive importer for the Phase 1 SQLite volume."""

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from .auth import ensure_initial_admin
from .database import SessionLocal
from .models import Card, Deck, Review


def as_datetime(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def value(row, key, default=None):
    return row[key] if key in row.keys() and row[key] is not None else default


def migrate(path: Path) -> tuple[int, int, int]:
    if not path.is_file():
        raise FileNotFoundError(f"SQLite dosyası bulunamadı: {path}")
    source = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    decks, cards, reviews = source.execute("SELECT * FROM decks").fetchall(), source.execute("SELECT * FROM cards").fetchall(), source.execute("SELECT * FROM reviews").fetchall()
    copied_decks = copied_cards = copied_reviews = 0
    with SessionLocal() as db:
        owner = ensure_initial_admin(db)
        for row in decks:
            if db.get(Deck, row["id"]):
                continue
            db.add(Deck(
                id=row["id"], owner_id=owner.id, name=row["name"],
                new_cards_per_day=value(row, "new_cards_per_day", 10), max_reviews_per_day=value(row, "max_reviews_per_day", 9999),
                desired_retention=value(row, "desired_retention", 0.9), created_at=as_datetime(row["created_at"]), updated_at=as_datetime(row["updated_at"]),
            )); copied_decks += 1
        db.flush()
        for row in cards:
            if db.get(Card, row["id"]):
                continue
            db.add(Card(
                id=row["id"], owner_id=owner.id, deck_id=row["deck_id"], front=row["front"], back=row["back"],
                language=value(row, "language", "other"), pronunciation=value(row, "pronunciation", ""), due_at=as_datetime(row["due_at"]),
                state=value(row, "state", "new"), fsrs_state=value(row, "fsrs_state", 1), fsrs_step=value(row, "fsrs_step", 0),
                stability=value(row, "stability"), difficulty=value(row, "difficulty"), last_review=as_datetime(value(row, "last_review")),
                introduced_at=as_datetime(value(row, "introduced_at")), interval_days=value(row, "interval_days", 0), reps=value(row, "reps", 0), lapses=value(row, "lapses", 0),
                created_at=as_datetime(row["created_at"]), updated_at=as_datetime(row["updated_at"]),
            )); copied_cards += 1
        db.flush()
        for row in reviews:
            if db.get(Review, row["id"]):
                continue
            db.add(Review(
                id=row["id"], owner_id=owner.id, card_id=row["card_id"], rating=row["rating"],
                state_before=value(row, "state_before", "new"), scheduled_days=value(row, "scheduled_days", 0),
                reviewed_at=as_datetime(row["reviewed_at"]), due_at=as_datetime(row["due_at"]), created_at=as_datetime(row["created_at"]),
            )); copied_reviews += 1
        db.commit()
    source.close()
    return copied_decks, copied_cards, copied_reviews


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate the old SQLite flashcard database into PostgreSQL")
    parser.add_argument("path", nargs="?", default="/legacy/flashcards.db")
    args = parser.parse_args()
    counts = migrate(Path(args.path))
    print(f"Migrated decks={counts[0]}, cards={counts[1]}, reviews={counts[2]}")
