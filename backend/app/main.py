import hashlib
import json
import os
import secrets
import shutil
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from .auth import clear_session, ensure_initial_admin, login, require_admin, require_user, set_session
from .content import (
    MAX_UPLOAD_BYTES,
    apkg_candidates,
    asset_path,
    copy_pdf_to_library,
    csv_candidates,
    data_dir,
    media_markdown,
    process_pdf_job,
    read_upload,
    save_asset,
)
from .database import Base, SessionLocal, engine, get_db
from .models import Asset, Card, DailyActivity, Deck, FsrsProfile, ImportJob, Invitation, OptimizationJob, PdfDocument, Review, Tombstone, User
from .scheduler import schedule_review
from .schemas import (
    ActivityData,
    AssetData,
    AuthCredentials,
    BootstrapResponse,
    CardData,
    DeckData,
    DeleteEvent,
    ImportCommitRequest,
    ImportPreview,
    InviteAccept,
    OptimizationResult,
    ProfileUpdate,
    QueueCounts,
    ReviewEvent,
    StatsResponse,
    StudyQueueResponse,
    SyncRequest,
    TombstoneData,
    UserData,
)


def utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def local_day(user: User, value: datetime | None = None) -> date:
    try:
        zone = ZoneInfo(user.timezone)
    except Exception:
        zone = timezone.utc
    return (value or utcnow()).astimezone(zone).date()


def migrate_schema() -> None:
    """Small additive migration for legacy SQLite and new PostgreSQL installs."""
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    additions: dict[str, dict[str, str]] = {
        "decks": {"owner_id": "VARCHAR(36)", "deleted_at": "DATETIME"},
        "cards": {
            "owner_id": "VARCHAR(36)", "source_pdf_id": "VARCHAR(36)", "source_page": "INTEGER",
            "source_excerpt": "TEXT NOT NULL DEFAULT ''", "deleted_at": "DATETIME",
            "language": "VARCHAR(16) NOT NULL DEFAULT 'other'", "pronunciation": "TEXT NOT NULL DEFAULT ''",
            "fsrs_state": "INTEGER NOT NULL DEFAULT 1", "fsrs_step": "INTEGER", "stability": "FLOAT",
            "difficulty": "FLOAT", "last_review": "DATETIME", "introduced_at": "DATETIME",
        },
        "reviews": {"owner_id": "VARCHAR(36)", "state_before": "VARCHAR(16) NOT NULL DEFAULT 'new'", "scheduled_days": "FLOAT NOT NULL DEFAULT 0"},
    }
    with engine.begin() as connection:
        for table, columns in additions.items():
            if table not in tables:
                continue
            existing = {column["name"] for column in inspect(engine).get_columns(table)}
            added_fsrs = False
            for column, definition in columns.items():
                if column not in existing:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))
                    added_fsrs = added_fsrs or (table == "cards" and column in {"fsrs_state", "fsrs_step", "stability", "difficulty", "last_review"})
            if table == "cards" and added_fsrs:
                connection.execute(text("""
                    UPDATE cards SET fsrs_state = CASE WHEN state = 'review' THEN 2 ELSE 1 END,
                    fsrs_step = CASE WHEN state = 'review' THEN NULL ELSE 0 END,
                    stability = CASE WHEN state = 'review' THEN MAX(COALESCE(interval_days, 1), 1) ELSE NULL END,
                    difficulty = CASE WHEN state = 'review' THEN 5 ELSE NULL END,
                    last_review = CASE WHEN state = 'review' THEN updated_at ELSE NULL END
                """))
    with SessionLocal() as db:
        admin = ensure_initial_admin(db)
        for table in ("decks", "cards", "reviews"):
            if table in tables:
                db.execute(text(f"UPDATE {table} SET owner_id = :owner WHERE owner_id IS NULL"), {"owner": admin.id})
        db.commit()


migrate_schema()

app = FastAPI(title="Quiet Flashcards", version="1.0.0")
origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


def user_data(user: User) -> UserData:
    return UserData(id=user.id, email=user.email, is_admin=user.is_admin, anki_started_on=user.anki_started_on, timezone=user.timezone, created_at=utc(user.created_at))


def deck_data(deck: Deck) -> DeckData:
    return DeckData(id=deck.id, name=deck.name, new_cards_per_day=deck.new_cards_per_day, max_reviews_per_day=deck.max_reviews_per_day, desired_retention=deck.desired_retention, created_at=utc(deck.created_at), updated_at=utc(deck.updated_at))


def card_data(card: Card) -> CardData:
    return CardData(
        id=card.id, deck_id=card.deck_id, front=card.front, back=card.back, language=card.language,
        pronunciation=card.pronunciation, source_pdf_id=card.source_pdf_id, source_page=card.source_page,
        source_excerpt=card.source_excerpt, fsrs_state=card.fsrs_state, fsrs_step=card.fsrs_step,
        stability=card.stability, difficulty=card.difficulty, last_review=utc(card.last_review),
        introduced_at=utc(card.introduced_at), due_at=utc(card.due_at), state=card.state,
        interval_days=card.interval_days, reps=card.reps, lapses=card.lapses,
        created_at=utc(card.created_at), updated_at=utc(card.updated_at),
    )


def owned_deck(db: Session, user: User, deck_id: str, include_deleted: bool = False) -> Deck:
    deck = db.get(Deck, deck_id)
    if not deck or deck.owner_id != user.id or (deck.deleted_at and not include_deleted):
        raise HTTPException(status_code=404, detail="Deste bulunamadı")
    return deck


def owned_card(db: Session, user: User, card_id: str, include_deleted: bool = False) -> Card:
    card = db.get(Card, card_id)
    if not card or card.owner_id != user.id or (card.deleted_at and not include_deleted):
        raise HTTPException(status_code=404, detail="Kart bulunamadı")
    return card


def snapshot(db: Session, user: User) -> BootstrapResponse:
    decks = db.scalars(select(Deck).where(Deck.owner_id == user.id, Deck.deleted_at.is_(None)).order_by(Deck.created_at)).all()
    cards = db.scalars(select(Card).where(Card.owner_id == user.id, Card.deleted_at.is_(None)).order_by(Card.created_at)).all()
    tombstones = db.scalars(select(Tombstone).where(Tombstone.owner_id == user.id).order_by(Tombstone.deleted_at.desc())).all()
    return BootstrapResponse(
        decks=[deck_data(item) for item in decks], cards=[card_data(item) for item in cards],
        tombstones=[TombstoneData(resource_type=item.resource_type, resource_id=item.resource_id, deleted_at=utc(item.deleted_at)) for item in tombstones],
        profile=user_data(user), server_time=utcnow(),
    )


def get_fsrs_parameters(db: Session, user_id: str) -> list[float] | None:
    profile = db.get(FsrsProfile, user_id)
    if not profile or profile.parameters_json in {"", "[]"}:
        return None
    try:
        parameters = json.loads(profile.parameters_json)
        return parameters if isinstance(parameters, list) and len(parameters) == 21 else None
    except json.JSONDecodeError:
        return None


def touch_activity(db: Session, user: User, at: datetime | None = None, reviews: int = 0, complete: bool = False) -> DailyActivity:
    day = local_day(user, at)
    activity = db.scalar(select(DailyActivity).where(DailyActivity.owner_id == user.id, DailyActivity.local_day == day))
    if not activity:
        activity = DailyActivity(id=str(uuid.uuid4()), owner_id=user.id, local_day=day, timezone=user.timezone, opened_at=at or utcnow())
        db.add(activity)
    activity.review_count = (activity.review_count or 0) + reviews
    activity.completed = bool(activity.completed) or complete
    activity.updated_at = utcnow()
    return activity


def delete_resource(db: Session, user: User, event: DeleteEvent) -> None:
    existing = db.scalar(select(Tombstone).where(Tombstone.owner_id == user.id, Tombstone.resource_type == event.resource_type, Tombstone.resource_id == event.resource_id))
    if existing:
        return
    deleted_at = utc(event.deleted_at) or utcnow()
    if event.resource_type == "deck":
        deck = owned_deck(db, user, event.resource_id, include_deleted=True)
        deck.deleted_at = deleted_at
        for card in db.scalars(select(Card).where(Card.deck_id == deck.id, Card.owner_id == user.id, Card.deleted_at.is_(None))).all():
            card.deleted_at = deleted_at
            db.add(Tombstone(id=str(uuid.uuid4()), owner_id=user.id, resource_type="card", resource_id=card.id, deleted_at=deleted_at))
    else:
        owned_card(db, user, event.resource_id, include_deleted=True).deleted_at = deleted_at
    db.add(Tombstone(id=str(uuid.uuid4()), owner_id=user.id, resource_type=event.resource_type, resource_id=event.resource_id, deleted_at=deleted_at))


def get_or_create_deck(db: Session, user: User, name: str) -> Deck:
    deck = db.scalar(select(Deck).where(Deck.owner_id == user.id, Deck.name == name, Deck.deleted_at.is_(None)))
    if deck:
        return deck
    now = utcnow()
    deck = Deck(id=str(uuid.uuid4()), owner_id=user.id, name=name[:120] or "İçe Aktarılan Deste", created_at=now, updated_at=now)
    db.add(deck)
    db.flush()
    return deck


def create_imported_cards(db: Session, user: User, job: ImportJob, request: ImportCommitRequest, source_pdf_id: str | None = None) -> int:
    payload = json.loads(job.payload_json)
    cards = request.cards
    if not cards:
        cards = request.cards.model_validate(payload.get("cards", [])) if False else []
    if not cards:
        raise HTTPException(status_code=422, detail="İçe aktarılacak kart seçilmedi")
    for item in cards:
        deck = get_or_create_deck(db, user, request.deck_name or item.deck or "İçe Aktarılan Deste")
        now = utcnow()
        card = Card(
            id=str(uuid.uuid4()), owner_id=user.id, deck_id=deck.id, front=item.front, back=item.back,
            language=item.language, pronunciation=item.pronunciation, state=item.state,
            due_at=utc(item.due_at) or now, interval_days=item.interval_days, reps=item.reps,
            lapses=item.lapses, fsrs_state=2 if item.state == "review" else 1,
            fsrs_step=None if item.state == "review" else 0,
            stability=max(item.interval_days, 1) if item.state == "review" else None,
            difficulty=5 if item.state == "review" else None,
            source_pdf_id=source_pdf_id, source_page=item.source_page, source_excerpt=item.source_excerpt,
            created_at=now, updated_at=now,
        )
        db.add(card)
    job.status = "committed"
    db.commit()
    return len(cards)


def stage_apkg_media(db: Session, user: User, job: ImportJob) -> dict[str, str]:
    """Copy safe attachments out of a validated Anki package."""
    if job.kind != "apkg":
        return {}
    payload = json.loads(job.payload_json or "{}")
    archive = Path(payload.get("path", ""))
    media = payload.get("media", {})
    if not archive.exists() or not isinstance(media, dict):
        return {}
    saved: dict[str, str] = {}
    try:
        with zipfile.ZipFile(archive) as package:
            members = set(package.namelist())
            for original_name, member_name in media.items():
                if not isinstance(original_name, str) or not isinstance(member_name, str):
                    continue
                if member_name not in members or ".." in Path(member_name).parts:
                    continue
                try:
                    asset = save_asset(db, user.id, original_name, package.read(member_name))
                except HTTPException:
                    # Unsupported extras do not block text-card import.
                    continue
                saved[original_name] = asset.id
    except (OSError, zipfile.BadZipFile):
        return {}
    return saved


def card_values(data: CardData) -> dict[str, object]:
    values = data.model_dump()
    for field in ("due_at", "last_review", "introduced_at", "created_at", "updated_at"):
        values[field] = utc(values[field])  # type: ignore[arg-type]
    return values


def import_preview(job: ImportJob) -> ImportPreview:
    payload = json.loads(job.payload_json or "{}")
    cards = payload.get("cards", payload.get("rows", []))
    return ImportPreview(id=job.id, kind=job.kind, status=job.status, filename=job.filename, cards=cards, skipped=int(payload.get("skipped", 0)), error=job.error)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/auth/status")
def auth_status() -> dict[str, bool]:
    return {"authentication_enabled": True}


@app.post("/api/auth/login", response_model=UserData)
def auth_login(data: AuthCredentials, response: Response, db: Session = Depends(get_db)) -> UserData:
    ensure_initial_admin(db)
    user = login(db, data.email, data.password)
    if not user:
        raise HTTPException(status_code=401, detail="E-posta veya şifre hatalı")
    set_session(response, user)
    return user_data(user)


@app.post("/api/auth/logout", status_code=204)
def auth_logout(response: Response) -> Response:
    clear_session(response)
    return response


@app.get("/api/me", response_model=UserData)
def get_me(user: User = Depends(require_user)) -> UserData:
    return user_data(user)


@app.patch("/api/me", response_model=UserData)
def update_profile(data: ProfileUpdate, user: User = Depends(require_user), db: Session = Depends(get_db)) -> UserData:
    user.anki_started_on = data.anki_started_on or user.anki_started_on
    user.timezone = data.timezone
    db.commit()
    return user_data(user)


@app.post("/api/admin/invitations")
def create_invitation(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, str]:
    raw = secrets.token_urlsafe(32)
    invitation = Invitation(id=str(uuid.uuid4()), token_hash=hashlib.sha256(raw.encode()).hexdigest(), created_by=admin.id, expires_at=utcnow() + timedelta(days=7))
    db.add(invitation)
    db.commit()
    return {"token": raw, "expires_at": invitation.expires_at.isoformat()}


@app.post("/api/auth/accept-invite", response_model=UserData)
def accept_invite(data: InviteAccept, response: Response, db: Session = Depends(get_db)) -> UserData:
    token_hash = hashlib.sha256(data.token.encode()).hexdigest()
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == token_hash))
    if not invitation or invitation.used_at or utc(invitation.expires_at) < utcnow():
        raise HTTPException(status_code=422, detail="Davet geçersiz veya süresi dolmuş")
    if db.scalar(select(User).where(User.email == data.email.strip().lower())):
        raise HTTPException(status_code=409, detail="Bu e-posta zaten kayıtlı")
    from .auth import password_hash
    user = User(id=str(uuid.uuid4()), email=data.email.strip().lower(), password_hash=password_hash.hash(data.password), anki_started_on=utcnow().date())
    invitation.used_at = utcnow()
    db.add(user)
    db.commit()
    set_session(response, user)
    return user_data(user)


@app.get("/api/bootstrap", response_model=BootstrapResponse)
def get_bootstrap(db: Session = Depends(get_db), user: User = Depends(require_user)) -> BootstrapResponse:
    touch_activity(db, user)
    db.commit()
    return snapshot(db, user)


@app.get("/api/study-queue", response_model=StudyQueueResponse)
def get_study_queue(db: Session = Depends(get_db), user: User = Depends(require_user)) -> StudyQueueResponse:
    current = utcnow()
    cards = db.scalars(select(Card).where(Card.owner_id == user.id, Card.deleted_at.is_(None), Card.due_at <= current)).all()
    decks = {deck.id: deck for deck in db.scalars(select(Deck).where(Deck.owner_id == user.id, Deck.deleted_at.is_(None))).all()}
    learning = sorted((card for card in cards if card.state == "learning"), key=lambda card: card.due_at)
    review_by_deck: dict[str, list[Card]] = {}
    new_by_deck: dict[str, list[Card]] = {}
    for card in cards:
        if card.state == "review": review_by_deck.setdefault(card.deck_id, []).append(card)
        elif card.state == "new": new_by_deck.setdefault(card.deck_id, []).append(card)
    review_cards: list[Card] = []
    new_cards: list[Card] = []
    today = local_day(user, current)
    for deck in decks.values():
        review_cards.extend(sorted(review_by_deck.get(deck.id, []), key=lambda card: card.due_at)[:deck.max_reviews_per_day])
        introduced = sum(1 for card in db.scalars(select(Card).where(Card.owner_id == user.id, Card.deck_id == deck.id)).all() if card.introduced_at and local_day(user, utc(card.introduced_at)) == today)
        new_cards.extend(sorted(new_by_deck.get(deck.id, []), key=lambda card: card.created_at)[:max(0, deck.new_cards_per_day - introduced)])
    review_cards.sort(key=lambda card: card.due_at)
    new_cards.sort(key=lambda card: card.created_at)
    return StudyQueueResponse(cards=[card_data(card) for card in learning + review_cards + new_cards], counts=QueueCounts(learning=len(learning), review=len(review_cards), new=len(new_cards), new_available=sum(len(cards) for cards in new_by_deck.values())))


@app.post("/api/decks", response_model=DeckData, status_code=201)
def create_deck(data: DeckData, db: Session = Depends(get_db), user: User = Depends(require_user)) -> DeckData:
    if db.get(Deck, data.id):
        raise HTTPException(status_code=409, detail="Deste kimliği zaten kullanılıyor")
    deck = Deck(id=data.id, owner_id=user.id, name=data.name, new_cards_per_day=data.new_cards_per_day, max_reviews_per_day=data.max_reviews_per_day, desired_retention=data.desired_retention, created_at=utc(data.created_at), updated_at=utc(data.updated_at))
    db.add(deck); db.commit(); db.refresh(deck)
    return deck_data(deck)


@app.put("/api/decks/{deck_id}", response_model=DeckData)
def update_deck(deck_id: str, data: DeckData, db: Session = Depends(get_db), user: User = Depends(require_user)) -> DeckData:
    deck = owned_deck(db, user, deck_id)
    deck.name, deck.new_cards_per_day, deck.max_reviews_per_day, deck.desired_retention, deck.updated_at = data.name, data.new_cards_per_day, data.max_reviews_per_day, data.desired_retention, utc(data.updated_at) or utcnow()
    db.commit(); return deck_data(deck)


@app.delete("/api/decks/{deck_id}", status_code=204)
def remove_deck(deck_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> Response:
    delete_resource(db, user, DeleteEvent(id=str(uuid.uuid4()), resource_type="deck", resource_id=deck_id, deleted_at=utcnow()))
    db.commit(); return Response(status_code=204)


@app.post("/api/cards", response_model=CardData, status_code=201)
def create_card(data: CardData, db: Session = Depends(get_db), user: User = Depends(require_user)) -> CardData:
    owned_deck(db, user, data.deck_id)
    if db.get(Card, data.id):
        raise HTTPException(status_code=409, detail="Kart kimliği zaten kullanılıyor")
    card = Card(**card_values(data), owner_id=user.id)
    db.add(card); db.commit(); return card_data(card)


@app.put("/api/cards/{card_id}", response_model=CardData)
def update_card(card_id: str, data: CardData, db: Session = Depends(get_db), user: User = Depends(require_user)) -> CardData:
    card = owned_card(db, user, card_id)
    owned_deck(db, user, data.deck_id)
    for field in ("deck_id", "front", "back", "language", "pronunciation", "source_pdf_id", "source_page", "source_excerpt"):
        setattr(card, field, getattr(data, field))
    card.updated_at = utc(data.updated_at) or utcnow()
    db.commit(); return card_data(card)


@app.delete("/api/cards/{card_id}", status_code=204)
def remove_card(card_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> Response:
    delete_resource(db, user, DeleteEvent(id=str(uuid.uuid4()), resource_type="card", resource_id=card_id, deleted_at=utcnow()))
    db.commit(); return Response(status_code=204)


@app.post("/api/sync", response_model=BootstrapResponse)
def sync(payload: SyncRequest, db: Session = Depends(get_db), user: User = Depends(require_user)) -> BootstrapResponse:
    for deletion in sorted(payload.deletions, key=lambda item: item.deleted_at):
        try: delete_resource(db, user, deletion)
        except HTTPException: pass
    for item in payload.decks:
        existing = db.get(Deck, item.id)
        if not existing:
            db.add(Deck(id=item.id, owner_id=user.id, name=item.name, new_cards_per_day=item.new_cards_per_day, max_reviews_per_day=item.max_reviews_per_day, desired_retention=item.desired_retention, created_at=utc(item.created_at), updated_at=utc(item.updated_at)))
        elif existing.owner_id == user.id and not existing.deleted_at and utc(item.updated_at) >= utc(existing.updated_at):
            existing.name, existing.new_cards_per_day, existing.max_reviews_per_day, existing.desired_retention, existing.updated_at = item.name, item.new_cards_per_day, item.max_reviews_per_day, item.desired_retention, utc(item.updated_at)
    db.flush()
    for item in payload.cards:
        deck = db.get(Deck, item.deck_id)
        if not deck or deck.owner_id != user.id or deck.deleted_at:
            continue
        existing = db.get(Card, item.id)
        if not existing:
            db.add(Card(**card_values(item), owner_id=user.id))
        elif existing.owner_id == user.id and not existing.deleted_at and utc(item.updated_at) >= utc(existing.updated_at):
            for field in ("deck_id", "front", "back", "language", "pronunciation", "source_pdf_id", "source_page", "source_excerpt"):
                setattr(existing, field, getattr(item, field))
            existing.updated_at = utc(item.updated_at)
    db.flush()
    parameters = get_fsrs_parameters(db, user.id)
    for event in sorted(payload.reviews, key=lambda review: review.reviewed_at):
        if db.get(Review, event.id): continue
        card = db.get(Card, event.card_id)
        if not card or card.owner_id != user.id or card.deleted_at: continue
        deck = owned_deck(db, user, card.deck_id)
        reviewed_at = utc(event.reviewed_at) or utcnow()
        prior_state = card.state
        result = schedule_review(fsrs_state=card.fsrs_state, fsrs_step=card.fsrs_step, stability=card.stability, difficulty=card.difficulty, due_at=utc(card.due_at), last_review=utc(card.last_review), rating=event.rating, reviewed_at=reviewed_at, desired_retention=deck.desired_retention, parameters=parameters)
        card.due_at, card.state, card.interval_days = result.due_at, result.app_state, result.interval_days
        card.fsrs_state, card.fsrs_step, card.stability, card.difficulty, card.last_review = result.fsrs_state, result.fsrs_step, result.stability, result.difficulty, result.last_review
        card.introduced_at = card.introduced_at or reviewed_at
        card.reps += 1; card.lapses += 1 if event.rating == 1 and prior_state == "review" else 0; card.updated_at = utcnow()
        db.add(Review(id=event.id, owner_id=user.id, card_id=card.id, rating=event.rating, state_before=prior_state, scheduled_days=result.scheduled_days, reviewed_at=reviewed_at, due_at=result.due_at))
        touch_activity(db, user, reviewed_at, reviews=1)
    for event in payload.activities:
        activity = db.scalar(select(DailyActivity).where(DailyActivity.owner_id == user.id, DailyActivity.local_day == event.local_day))
        if not activity:
            activity = DailyActivity(id=event.id, owner_id=user.id, local_day=event.local_day, timezone=event.timezone, opened_at=utc(event.opened_at), review_count=event.review_count, completed=event.completed)
            db.add(activity)
        else:
            activity.review_count = max(activity.review_count, event.review_count)
            activity.completed = activity.completed or event.completed
    db.commit()
    return snapshot(db, user)


@app.post("/api/assets", response_model=AssetData, status_code=201)
async def upload_asset(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require_user)) -> AssetData:
    data, filename, _ = await read_upload(file, maximum=20 * 1024 * 1024)
    asset = save_asset(db, user.id, filename, data)
    db.commit()
    return AssetData(id=asset.id, filename=asset.filename, mime_type=asset.mime_type, size_bytes=asset.size_bytes)


@app.get("/api/assets/{asset_id}")
def download_asset(asset_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> FileResponse:
    asset = db.get(Asset, asset_id)
    if not asset or asset.owner_id != user.id or not asset_path(asset).is_file():
        raise HTTPException(status_code=404, detail="Medya bulunamadı")
    return FileResponse(asset_path(asset), media_type=asset.mime_type, filename=asset.filename)


@app.post("/api/imports/csv/preview", response_model=ImportPreview)
async def preview_csv(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require_user)) -> ImportPreview:
    data, filename, checksum = await read_upload(file)
    payload = csv_candidates(data)
    job = ImportJob(id=str(uuid.uuid4()), owner_id=user.id, kind="csv", status="preview", filename=filename, checksum=checksum, payload_json=json.dumps(payload, ensure_ascii=False))
    db.add(job); db.commit()
    return import_preview(job)


@app.post("/api/imports/apkg/preview", response_model=ImportPreview)
async def preview_apkg(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require_user)) -> ImportPreview:
    data, filename, checksum = await read_upload(file)
    existing = db.scalar(select(ImportJob).where(ImportJob.owner_id == user.id, ImportJob.kind == "apkg", ImportJob.checksum == checksum, ImportJob.status == "committed"))
    if existing:
        raise HTTPException(status_code=409, detail="Bu Anki paketi daha önce içe aktarıldı")
    staged = data_dir("IMPORT_DIR") / f"{uuid.uuid4()}.apkg"
    staged.write_bytes(data)
    payload = apkg_candidates(staged)
    payload["path"] = str(staged)
    job = ImportJob(id=str(uuid.uuid4()), owner_id=user.id, kind="apkg", status="preview", filename=filename, checksum=checksum, payload_json=json.dumps(payload, ensure_ascii=False))
    db.add(job); db.commit()
    return import_preview(job)


@app.get("/api/imports/{job_id}", response_model=ImportPreview)
def get_import(job_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> ImportPreview:
    job = db.get(ImportJob, job_id)
    if not job or job.owner_id != user.id: raise HTTPException(status_code=404, detail="İçe aktarma bulunamadı")
    return import_preview(job)


@app.post("/api/imports/{job_id}/commit")
def commit_import(job_id: str, request: ImportCommitRequest, db: Session = Depends(get_db), user: User = Depends(require_user)) -> dict[str, int]:
    job = db.get(ImportJob, job_id)
    if not job or job.owner_id != user.id or job.kind not in {"csv", "apkg"}: raise HTTPException(status_code=404, detail="İçe aktarma bulunamadı")
    if job.status == "committed": raise HTTPException(status_code=409, detail="Bu içe aktarma zaten tamamlandı")
    if job.kind == "apkg":
        attachments = stage_apkg_media(db, user, job)
        for candidate in request.cards:
            candidate.front = media_markdown(candidate.front, attachments)
            candidate.back = media_markdown(candidate.back, attachments)
    return {"created": create_imported_cards(db, user, job, request)}


@app.post("/api/pdf-imports", response_model=ImportPreview, status_code=202)
async def create_pdf_import(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require_user)) -> ImportPreview:
    data, filename, checksum = await read_upload(file)
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=422, detail="Yalnızca PDF yüklenebilir")
    document, path = copy_pdf_to_library(user.id, filename, data)
    db.add(document); db.flush()
    job = ImportJob(id=str(uuid.uuid4()), owner_id=user.id, kind="pdf", status="queued", filename=filename, checksum=checksum, payload_json=json.dumps({"path": str(path), "pdf_document_id": document.id}, ensure_ascii=False))
    db.add(job); db.commit()
    return import_preview(job)


@app.get("/api/pdf-imports/{job_id}", response_model=ImportPreview)
def get_pdf_import(job_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> ImportPreview:
    job = db.get(ImportJob, job_id)
    if not job or job.owner_id != user.id or job.kind != "pdf": raise HTTPException(status_code=404, detail="PDF işi bulunamadı")
    return import_preview(job)


@app.post("/api/pdf-imports/{job_id}/commit")
def commit_pdf_import(job_id: str, request: ImportCommitRequest, db: Session = Depends(get_db), user: User = Depends(require_user)) -> dict[str, int]:
    job = db.get(ImportJob, job_id)
    if not job or job.owner_id != user.id or job.kind != "pdf" or job.status != "preview": raise HTTPException(status_code=422, detail="PDF kartları henüz hazır değil")
    document_id = json.loads(job.payload_json).get("pdf_document_id")
    return {"created": create_imported_cards(db, user, job, request, source_pdf_id=document_id)}


@app.get("/api/pdfs/{document_id}/pages/{page}")
def source_pdf_page(document_id: str, page: int, db: Session = Depends(get_db), user: User = Depends(require_user)) -> FileResponse:
    document = db.get(PdfDocument, document_id)
    path = data_dir("PDF_DIR") / document.storage_name if document else None
    if not document or document.owner_id != user.id or document.deleted_at or not path or not path.exists() or page < 1 or page > document.page_count:
        raise HTTPException(status_code=404, detail="PDF veya sayfa bulunamadı")
    return FileResponse(path, media_type="application/pdf", filename=document.filename, headers={"Content-Disposition": f'inline; filename="{document.filename}"'})


@app.delete("/api/pdfs/{document_id}", status_code=204)
def delete_pdf(document_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> Response:
    document = db.get(PdfDocument, document_id)
    if not document or document.owner_id != user.id: raise HTTPException(status_code=404, detail="PDF bulunamadı")
    document.deleted_at = utcnow()
    path = data_dir("PDF_DIR") / document.storage_name
    if path.exists(): path.unlink()
    db.commit(); return Response(status_code=204)


@app.get("/api/stats", response_model=StatsResponse)
def stats(db: Session = Depends(get_db), user: User = Depends(require_user)) -> StatsResponse:
    activities = db.scalars(select(DailyActivity).where(DailyActivity.owner_id == user.id).order_by(DailyActivity.local_day.desc()).limit(28)).all()
    activities = list(reversed(activities))
    ratings = {str(value): int(count) for value, count in db.execute(select(Review.rating, func.count()).where(Review.owner_id == user.id).group_by(Review.rating)).all()}
    days = {item.local_day for item in activities if item.review_count > 0}
    streak = 0
    cursor = local_day(user)
    while cursor in days:
        streak += 1; cursor -= timedelta(days=1)
    longest = current = 0
    for item in activities:
        if item.review_count: current += 1; longest = max(longest, current)
        else: current = 0
    total = db.scalar(select(func.count()).select_from(Review).where(Review.owner_id == user.id)) or 0
    card_count = db.scalar(select(func.count()).select_from(Card).where(Card.owner_id == user.id, Card.deleted_at.is_(None))) or 0
    active_days = db.scalar(select(func.count()).select_from(DailyActivity).where(DailyActivity.owner_id == user.id, DailyActivity.review_count > 0)) or 0
    return StatsResponse(days=[ActivityData(local_day=item.local_day, review_count=item.review_count, completed=item.completed, opened_at=utc(item.opened_at)) for item in activities], reviews_by_rating=ratings, total_reviews=total, current_streak=streak, longest_streak=longest, active_days=active_days, can_optimize=total >= 400 and card_count >= 50)


@app.post("/api/fsrs/optimize", response_model=OptimizationResult, status_code=202)
def start_optimization(db: Session = Depends(get_db), user: User = Depends(require_user)) -> OptimizationResult:
    total = db.scalar(select(func.count()).select_from(Review).where(Review.owner_id == user.id)) or 0
    card_count = db.scalar(select(func.count()).select_from(Card).where(Card.owner_id == user.id, Card.deleted_at.is_(None))) or 0
    if total < 400 or card_count < 50: raise HTTPException(status_code=422, detail="Optimizasyon için en az 400 review ve 50 kart gerekir")
    job = OptimizationJob(id=str(uuid.uuid4()), owner_id=user.id)
    db.add(job); db.commit()
    return OptimizationResult(id=job.id, status=job.status)


@app.get("/api/fsrs/optimize/{job_id}", response_model=OptimizationResult)
def optimization_status(job_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> OptimizationResult:
    job = db.get(OptimizationJob, job_id)
    if not job or job.owner_id != user.id: raise HTTPException(status_code=404, detail="Optimizasyon bulunamadı")
    return OptimizationResult(id=job.id, status=job.status, parameters=json.loads(job.parameters_json or "[]"), error=job.error)


@app.post("/api/fsrs/optimize/{job_id}/apply", response_model=OptimizationResult)
def apply_optimization(job_id: str, db: Session = Depends(get_db), user: User = Depends(require_user)) -> OptimizationResult:
    job = db.get(OptimizationJob, job_id)
    if not job or job.owner_id != user.id or job.status != "ready": raise HTTPException(status_code=422, detail="Uygulanabilir optimizasyon sonucu yok")
    profile = db.get(FsrsProfile, user.id) or FsrsProfile(owner_id=user.id)
    profile.parameters_json, profile.optimized_at = job.parameters_json, utcnow()
    db.add(profile); db.commit()
    return OptimizationResult(id=job.id, status="applied", parameters=json.loads(job.parameters_json))
