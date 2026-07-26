"""Cookie sessions and compatibility support for the legacy APP_TOKEN."""

import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .models import User

SESSION_COOKIE = "flashcards_session"
bearer = HTTPBearer(auto_error=False)
password_hash = PasswordHash.recommended()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def secret_key() -> str:
    return os.getenv("AUTH_SECRET") or os.getenv("APP_TOKEN") or "development-only-change-me"


def session_lifetime_days() -> int:
    return max(1, int(os.getenv("SESSION_DAYS", "30")))


def ensure_initial_admin(db: Session) -> User:
    admin = db.scalar(select(User).where(User.is_admin.is_(True)))
    if admin:
        return admin
    legacy_token = os.getenv("APP_TOKEN", "")
    password = os.getenv("INITIAL_ADMIN_PASSWORD") or legacy_token
    if not password:
        # This path only exists for fresh local development. Production Compose
        # requires INITIAL_ADMIN_PASSWORD through .env.example.
        password = secrets.token_urlsafe(24)
    admin = User(
        id=str(uuid.uuid4()),
        email=os.getenv("INITIAL_ADMIN_EMAIL", "owner@self-fsrs.local").strip().lower(),
        password_hash=password_hash.hash(password),
        is_admin=True,
        anki_started_on=utcnow().date(),
        timezone=os.getenv("DEFAULT_TIMEZONE", "Europe/Istanbul"),
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin


def issue_session(user: User) -> str:
    now = utcnow()
    return jwt.encode(
        {"sub": user.id, "email": user.email, "iat": now, "exp": now + timedelta(days=session_lifetime_days())},
        secret_key(),
        algorithm="HS256",
    )


def set_session(response: Response, user: User) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        issue_session(user),
        max_age=session_lifetime_days() * 86400,
        httponly=True,
        samesite="lax",
        secure=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
        path="/",
    )


def clear_session(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def user_from_token(token: str, db: Session) -> User | None:
    try:
        payload = jwt.decode(token, secret_key(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    subject = payload.get("sub")
    return db.get(User, subject) if isinstance(subject, str) else None


def require_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    user = user_from_token(token, db) if token else None
    if user:
        return user
    expected = os.getenv("APP_TOKEN", "")
    if expected and credentials and secrets.compare_digest(credentials.credentials, expected):
        return ensure_initial_admin(db)
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Oturum açmanız gerekiyor")


def require_admin(user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Yönetici yetkisi gerekiyor")
    return user


def login(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user or not password_hash.verify(password, user.password_hash):
        return None
    return user
