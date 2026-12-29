import hashlib
import os
import secrets
from datetime import timedelta
import bcrypt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session as DB
from sqlalchemy import select, delete
from database import get_db
from models import Account, Session, now

COOKIE = "chat_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
SECURE_COOKIE = os.environ.get("COOKIE_SECURE", "true").lower() == "true"
hasher = PasswordHasher()
dummy_hash = hasher.hash(secrets.token_hex(32))

def hash_password(password: str):
    return hasher.hash(password)

def password_valid(password: str, stored: str):
    try:
        if stored.startswith(("$2b$", "$2a$", "$2y$")):
            return bcrypt.checkpw(password.encode(), stored.encode())
        return hasher.verify(stored, password)
    except (VerificationError, InvalidHashError, ValueError):
        return False

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def account_for_token(db: DB, token: str | None):
    if not token or len(token) > 200:
        return None
    session = db.get(Session, digest(token))
    if not session or session.expires_at <= now():
        return None
    user = db.get(Account, session.user_id)
    return user if user and not user.deleted_at else None

def get_current_user(request: Request, db: DB = Depends(get_db, scope="function")):
    user = account_for_token(db, request.cookies.get(COOKIE))
    if not user:
        raise HTTPException(401, "Please sign in.")
    return user

def login_session(db: DB, user: Account, response: Response, old_token=None):
    if old_token:
        db.execute(delete(Session).where(Session.token_hash == digest(old_token)))
    token = secrets.token_urlsafe(48)
    db.execute(delete(Session).where(Session.expires_at <= now()))
    db.add(Session(token_hash=digest(token), user_id=user.id, expires_at=now()+timedelta(seconds=SESSION_SECONDS)))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=SECURE_COOKIE, samesite="strict", path="/")

def logout_session(db, response, token):
    if token:
        db.execute(delete(Session).where(Session.token_hash == digest(token)))
        db.commit()
    response.delete_cookie(COOKIE, path="/", secure=SECURE_COOKIE, httponly=True, samesite="strict")
