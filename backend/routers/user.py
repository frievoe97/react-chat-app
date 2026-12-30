import os
import secrets
import time
from collections import defaultdict, deque
from threading import Lock
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, Query
from sqlalchemy import select, or_, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB
from auth import COOKIE, dummy_hash, get_current_user, hash_password, password_valid, login_session, logout_session, hasher
from database import get_db
from models import Account, Chat, Membership, Session, now
from schemas import Register, Login, Keys, Profile, DeleteAccount
from service import public_user, self_user, member_ids, event_message
from realtime import hub, peers

router = APIRouter()
attempts = defaultdict(deque)
attempt_lock = Lock()

def throttle(request, category, limit, seconds=60):
    # Single-instance limit; do not trust arbitrary forwarded headers.
    key = (request.client.host if request.client else "unknown", category)
    with attempt_lock:
        current = time.monotonic()
        if len(attempts) >= 5000:
            for k, entries in list(attempts.items()):
                if not entries or current - entries[-1] > 300:
                    del attempts[k]
            if key not in attempts and len(attempts) >= 5000:
                raise HTTPException(429, "Too many requests. Try again later.")
        entries = attempts[key]
        while entries and current - entries[0] > seconds:
            entries.popleft()
        if len(entries) >= limit:
            raise HTTPException(429, "Too many requests. Try again later.")
        entries.append(current)

@router.post("/auth/register", status_code=201)
def register(data: Register, request: Request, response: Response, db: DB=Depends(get_db, scope="function")):
    throttle(request, "register", 10)
    if os.getenv("ALLOW_REGISTRATION", "true").lower() != "true":
        raise HTTPException(403, "Registration is closed.")
    if not data.display_name.strip():
        raise HTTPException(422, "Name is required.")
    user = Account(username=data.username.lower(), display_name=data.display_name.strip(), password_hash=hash_password(data.password))
    db.add(user)
    try:
        db.flush()
        login_session(db, user, response, request.cookies.get(COOKIE))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Username already taken.")
    return self_user(user)

@router.post("/auth/login")
def login(data: Login, request: Request, response: Response, db: DB=Depends(get_db, scope="function")):
    throttle(request, "login", 30)
    user = db.scalar(select(Account).where(Account.username == data.username.lower(), Account.deleted_at.is_(None)))
    if not password_valid(data.password, user.password_hash if user else dummy_hash) or not user:
        raise HTTPException(401, "Incorrect username or password.")
    if not user.password_hash.startswith("$argon2") or hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(data.password)
    login_session(db, user, response, request.cookies.get(COOKIE))
    return self_user(user)

@router.post("/auth/logout")
def logout(request: Request, response: Response, background: BackgroundTasks, db: DB=Depends(get_db, scope="function")):
    token = request.cookies.get(COOKIE)
    logout_session(db, response, token)
    background.add_task(hub.close_token, token)
    return {"ok": True}

@router.get("/me")
def me(user: Account=Depends(get_current_user)):
    return self_user(user)

@router.patch("/me")
def update_profile(data: Profile, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    if not data.display_name.strip():
        raise HTTPException(422, "Name is required.")
    user.display_name = data.display_name.strip()
    user.show_presence = data.show_presence
    db.commit()
    background.add_task(hub.emit, peers(db, user.id), {"type":"profile", "user_id":user.id})
    return self_user(user)

@router.put("/me/keys")
def setup_keys(data: Keys, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    if data.account_id != user.id:
        raise HTTPException(409, "The signed-in account changed. Refresh and try again.")
    # Keys are immutable in this release; forced replacement silently breaks trust/history.
    locked = db.scalar(select(Account).where(Account.id == user.id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if locked.public_key:
        raise HTTPException(409, "Keys already exist. Unlock your existing encryption key.")
    if not data.public_key.startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----") or not data.encrypted_private_key.startswith("-----BEGIN PGP PRIVATE KEY BLOCK-----"):
        raise HTTPException(422, "Expected OpenPGP keys.")
    locked.public_key = data.public_key
    locked.encrypted_private_key = data.encrypted_private_key
    db.commit()
    background.add_task(hub.emit, peers(db, user.id), {"type":"profile", "user_id":user.id})
    return self_user(locked)

@router.get("/users")
def search_users(q: str=Query(min_length=2, max_length=100), user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    term = q.strip().lower()
    if len(term) < 2:
        return []
    result = db.scalars(select(Account).where(Account.id != user.id, Account.deleted_at.is_(None), or_(Account.username.icontains(term, autoescape=True), Account.display_name.icontains(term, autoescape=True))).order_by(Account.username).limit(30))
    return [public_user(u) for u in result]


@router.delete("/me")
def delete_account(data: DeleteAccount, request: Request, response: Response, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    throttle(request, "delete_account", 10)
    if not password_valid(data.password, user.password_hash):
        raise HTTPException(403, "Incorrect password.")
    db.scalar(select(Account).where(Account.id == user.id).with_for_update(key_share=True).execution_options(populate_existing=True))
    own = list(db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.active).order_by(Membership.chat_id)))
    # Serialize with group changes; owners may not disappear without transferring ownership.
    chats = {}
    for member in own:
        chats[member.chat_id] = db.scalar(select(Chat).where(Chat.id == member.chat_id).with_for_update())
    db.expire_all()
    own = list(db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.active).order_by(Membership.chat_id)))
    if any(m.role == "owner" for m in own):
        raise HTTPException(409, "Transfer ownership or delete your groups before deleting your account.")
    changed = {}
    for member in own:
        chat = chats.get(member.chat_id)
        if chat is None:
            raise HTTPException(409, "Membership changed. Try again.")
        member.active = False
        member.left_at = now()
        chat.revision += 1
        if chat.kind == "group":
            event_message(db, chat, f"{user.display_name} left the group.")
        db.flush()
        changed[chat.id] = member_ids(db,chat.id)
    from models import PushSubscription
    db.execute(delete(PushSubscription).where(PushSubscription.user_id == user.id))
    db.execute(delete(Session).where(Session.user_id == user.id))
    user.deleted_at = now()
    user.username = "removed-" + secrets.token_hex(10)
    user.display_name = "Deleted user"
    user.password_hash = "deleted"
    user.encrypted_private_key = None
    user.show_presence = False
    # Public key remains to verify previously signed messages stored by other users.
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    for cid, ids in changed.items():
        background.add_task(hub.emit, ids, {"type":"chat_changed", "chat_id":cid})
        background.add_task(hub.emit, [user.id], {"type":"chat_removed", "chat_id":cid})
    background.add_task(hub.close_token, request.cookies.get(COOKIE))
    return {"ok":True}
