import os
import secrets
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from .database import Base, engine, get_db
from .models import Card, Deck, Review
from .scheduler import schedule_review
from .schemas import BootstrapResponse, CardData, DeckData, ReviewEvent, SyncRequest


def migrate_schema() -> None:
    """Apply the tiny additive migration needed by existing SQLite installs."""
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    if "cards" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("cards")}
    additions = {
        "language": "VARCHAR(16) NOT NULL DEFAULT 'other'",
        "pronunciation": "TEXT NOT NULL DEFAULT ''",
    }
    with engine.begin() as connection:
        for column, definition in additions.items():
            if column not in columns:
                connection.execute(text(f"ALTER TABLE cards ADD COLUMN {column} {definition}"))


migrate_schema()

app = FastAPI(title="Offline-first Flashcards", version="0.1.0")
origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
bearer = HTTPBearer(auto_error=False)


def require_token(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
    """Optional one-user token gate; Tailscale remains the outer access boundary."""
    expected = os.getenv("APP_TOKEN", "")
    if expected and (not credentials or not secrets.compare_digest(credentials.credentials, expected)):
        raise HTTPException(status_code=401, detail="Geçersiz veya eksik uygulama anahtarı")


def utc(value: datetime) -> datetime:
    """Normalise SQLite's potentially naive timestamps for the JSON API."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def deck_data(deck: Deck) -> DeckData:
    return DeckData(id=deck.id, name=deck.name, created_at=utc(deck.created_at), updated_at=utc(deck.updated_at))


def card_data(card: Card) -> CardData:
    return CardData(
        id=card.id,
        deck_id=card.deck_id,
        front=card.front,
        back=card.back,
        language=card.language,
        pronunciation=card.pronunciation,
        due_at=utc(card.due_at),
        state=card.state,
        interval_days=card.interval_days,
        reps=card.reps,
        lapses=card.lapses,
        created_at=utc(card.created_at),
        updated_at=utc(card.updated_at),
    )


def snapshot(db: Session) -> BootstrapResponse:
    decks = db.scalars(select(Deck).order_by(Deck.created_at)).all()
    cards = db.scalars(select(Card).order_by(Card.created_at)).all()
    return BootstrapResponse(
        decks=[deck_data(deck) for deck in decks],
        cards=[card_data(card) for card in cards],
        server_time=datetime.now(timezone.utc),
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/auth/status")
def auth_status() -> dict[str, bool]:
    return {"authentication_enabled": bool(os.getenv("APP_TOKEN", ""))}


@app.get("/api/bootstrap", response_model=BootstrapResponse, dependencies=[Depends(require_token)])
def get_bootstrap(db: Session = Depends(get_db)) -> BootstrapResponse:
    return snapshot(db)


@app.get("/api/due", response_model=list[CardData], dependencies=[Depends(require_token)])
def get_due(db: Session = Depends(get_db)) -> list[CardData]:
    now = datetime.now(timezone.utc)
    cards = db.scalars(select(Card).where(Card.due_at <= now).order_by(Card.due_at)).all()
    return [card_data(card) for card in cards]


@app.post("/api/decks", response_model=DeckData, status_code=201, dependencies=[Depends(require_token)])
def create_deck(data: DeckData, db: Session = Depends(get_db)) -> DeckData:
    if db.get(Deck, data.id):
        raise HTTPException(status_code=409, detail="Deck ID already exists")
    deck = Deck(id=data.id, name=data.name, created_at=utc(data.created_at), updated_at=utc(data.updated_at))
    db.add(deck)
    db.commit()
    db.refresh(deck)
    return deck_data(deck)


@app.post("/api/cards", response_model=CardData, status_code=201, dependencies=[Depends(require_token)])
def create_card(data: CardData, db: Session = Depends(get_db)) -> CardData:
    if not db.get(Deck, data.deck_id):
        raise HTTPException(status_code=404, detail="Deck not found")
    if db.get(Card, data.id):
        raise HTTPException(status_code=409, detail="Card ID already exists")
    card = Card(
        id=data.id,
        deck_id=data.deck_id,
        front=data.front,
        back=data.back,
        language=data.language,
        pronunciation=data.pronunciation,
        due_at=utc(data.due_at),
        state=data.state,
        interval_days=data.interval_days,
        reps=data.reps,
        lapses=data.lapses,
        created_at=utc(data.created_at),
        updated_at=utc(data.updated_at),
    )
    db.add(card)
    db.commit()
    db.refresh(card)
    return card_data(card)


@app.post("/api/sync", response_model=BootstrapResponse, dependencies=[Depends(require_token)])
def sync(payload: SyncRequest, db: Session = Depends(get_db)) -> BootstrapResponse:
    """Apply locally queued operations, then return the canonical single-user snapshot.

    Client-generated IDs make creating cards and retries idempotent. Review rows
    also use a client-generated event ID, so a network failure cannot double count.
    """
    for item in payload.decks:
        if not db.get(Deck, item.id):
            db.add(
                Deck(
                    id=item.id,
                    name=item.name,
                    created_at=utc(item.created_at),
                    updated_at=utc(item.updated_at),
                )
            )
    db.flush()

    for item in payload.cards:
        if not db.get(Deck, item.deck_id):
            raise HTTPException(status_code=422, detail=f"Deck {item.deck_id} does not exist")
        if not db.get(Card, item.id):
            db.add(
                Card(
                    id=item.id,
                    deck_id=item.deck_id,
                    front=item.front,
                    back=item.back,
                    language=item.language,
                    pronunciation=item.pronunciation,
                    due_at=utc(item.due_at),
                    state=item.state,
                    interval_days=item.interval_days,
                    reps=item.reps,
                    lapses=item.lapses,
                    created_at=utc(item.created_at),
                    updated_at=utc(item.updated_at),
                )
            )
    db.flush()

    for event in sorted(payload.reviews, key=lambda review: review.reviewed_at):
        if db.get(Review, event.id):
            continue
        card = db.get(Card, event.card_id)
        if not card:
            raise HTTPException(status_code=422, detail=f"Card {event.card_id} does not exist")
        reviewed_at = utc(event.reviewed_at)
        result = schedule_review(
            state=card.state,
            interval_days=card.interval_days,
            reps=card.reps,
            lapses=card.lapses,
            rating=event.rating,
            reviewed_at=reviewed_at,
        )
        card.due_at = result.due_at
        card.state = result.state
        card.interval_days = result.interval_days
        card.reps = result.reps
        card.lapses = result.lapses
        card.updated_at = datetime.now(timezone.utc)
        db.add(Review(id=event.id, card_id=card.id, rating=event.rating, reviewed_at=reviewed_at, due_at=result.due_at))

    db.commit()
    return snapshot(db)
