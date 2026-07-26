from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class UserData(BaseModel):
    id: str
    email: str
    is_admin: bool
    anki_started_on: date | None = None
    timezone: str
    created_at: datetime


class AuthCredentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=200)


class InviteAccept(AuthCredentials):
    token: str = Field(min_length=16, max_length=512)


class ProfileUpdate(BaseModel):
    anki_started_on: date | None = None
    timezone: str = Field(default="Europe/Istanbul", min_length=1, max_length=64)


class DeckData(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=120)
    new_cards_per_day: int = Field(default=10, ge=0, le=999)
    max_reviews_per_day: int = Field(default=9999, ge=1, le=99999)
    desired_retention: float = Field(default=0.9, ge=0.7, le=0.97)
    created_at: datetime
    updated_at: datetime


class CardData(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    deck_id: str = Field(min_length=1, max_length=36)
    front: str = Field(min_length=1)
    back: str = Field(min_length=1)
    language: Literal["chinese", "japanese", "korean", "other"] = "other"
    pronunciation: str = ""
    source_pdf_id: str | None = None
    source_page: int | None = Field(default=None, ge=1)
    source_excerpt: str = ""
    due_at: datetime
    state: Literal["new", "learning", "review"] = "new"
    fsrs_state: int = Field(default=1, ge=1, le=3)
    fsrs_step: int | None = Field(default=0, ge=0)
    stability: float | None = None
    difficulty: float | None = None
    last_review: datetime | None = None
    introduced_at: datetime | None = None
    interval_days: float = 0
    reps: int = 0
    lapses: int = 0
    created_at: datetime
    updated_at: datetime


class ReviewEvent(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    card_id: str = Field(min_length=1, max_length=36)
    rating: int = Field(ge=1, le=4)
    reviewed_at: datetime


class DeleteEvent(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    resource_type: Literal["card", "deck"]
    resource_id: str = Field(min_length=1, max_length=36)
    deleted_at: datetime


class ActivityEvent(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    local_day: date
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    opened_at: datetime
    review_count: int = Field(default=0, ge=0)
    completed: bool = False


class SyncRequest(BaseModel):
    decks: list[DeckData] = []
    cards: list[CardData] = []
    reviews: list[ReviewEvent] = []
    deletions: list[DeleteEvent] = []
    activities: list[ActivityEvent] = []


class TombstoneData(BaseModel):
    resource_type: Literal["card", "deck"]
    resource_id: str
    deleted_at: datetime


class ActivityData(BaseModel):
    local_day: date
    review_count: int
    completed: bool
    opened_at: datetime


class BootstrapResponse(BaseModel):
    decks: list[DeckData]
    cards: list[CardData]
    tombstones: list[TombstoneData] = []
    profile: UserData | None = None
    server_time: datetime


class QueueCounts(BaseModel):
    learning: int
    review: int
    new: int
    new_available: int


class StudyQueueResponse(BaseModel):
    cards: list[CardData]
    counts: QueueCounts


class AssetData(BaseModel):
    id: str
    filename: str
    mime_type: str
    size_bytes: int


class ImportPreview(BaseModel):
    id: str
    kind: str
    status: str
    filename: str
    cards: list[dict[str, Any]] = []
    skipped: int = 0
    error: str = ""


class ImportedCard(BaseModel):
    front: str = Field(min_length=1)
    back: str = Field(min_length=1)
    deck: str | None = None
    language: Literal["chinese", "japanese", "korean", "other"] = "other"
    pronunciation: str = ""
    state: Literal["new", "learning", "review"] = "new"
    due_at: datetime | None = None
    interval_days: float = 0
    reps: int = 0
    lapses: int = 0
    source_page: int | None = Field(default=None, ge=1)
    source_excerpt: str = ""


class ImportCommitRequest(BaseModel):
    deck_name: str | None = Field(default=None, max_length=120)
    cards: list[ImportedCard] = Field(default_factory=list, max_length=5000)


class OptimizationResult(BaseModel):
    id: str
    status: str
    parameters: list[float] = []
    error: str = ""


class StatsResponse(BaseModel):
    days: list[ActivityData]
    reviews_by_rating: dict[str, int]
    total_reviews: int
    current_streak: int
    longest_streak: int
    active_days: int
    can_optimize: bool
