from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DeckData(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=120)
    created_at: datetime
    updated_at: datetime


class CardData(BaseModel):
    id: str = Field(min_length=1, max_length=36)
    deck_id: str = Field(min_length=1, max_length=36)
    front: str = Field(min_length=1)
    back: str = Field(min_length=1)
    language: Literal["chinese", "japanese", "korean", "other"] = "other"
    pronunciation: str = ""
    due_at: datetime
    state: Literal["new", "learning", "review"] = "new"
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


class SyncRequest(BaseModel):
    decks: list[DeckData] = []
    cards: list[CardData] = []
    reviews: list[ReviewEvent] = []


class BootstrapResponse(BaseModel):
    decks: list[DeckData]
    cards: list[CardData]
    server_time: datetime
