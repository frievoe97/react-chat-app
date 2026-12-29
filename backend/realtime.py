from collections import defaultdict
import asyncio
import os
from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
from sqlalchemy import select
from auth import COOKIE, account_for_token
from database import SessionLocal
from models import Account, Chat, Membership, now


def active_ids(db, chat_id):
    return list(db.scalars(select(Membership.user_id).where(Membership.chat_id == chat_id, Membership.active)).all())


def peers(db, uid):
    own_chats = select(Membership.chat_id).join(Chat).where(Membership.user_id == uid, Membership.active, Chat.deleted_at.is_(None))
    return list(db.scalars(select(Membership.user_id).where(Membership.chat_id.in_(own_chats), Membership.active).distinct()))


def socket_identity(token):
    with SessionLocal() as db:
        user = account_for_token(db, token)
        if user:
            return user.id, user.show_presence, peers(db, user.id)
        return None


def token_valid(token):
    with SessionLocal() as db:
        return account_for_token(db, token) is not None


def typing_recipients(token, uid, cid):
    with SessionLocal() as db:
        user = account_for_token(db, token)
        if not user or user.id != uid:
            return None
        member = db.scalar(select(Membership).join(Chat).where(Membership.chat_id == cid, Membership.user_id == uid, Membership.active, Chat.deleted_at.is_(None)))
        return [i for i in active_ids(db, cid) if i != uid] if member else []


def offline_presence(uid):
    with SessionLocal() as db:
        user = db.get(Account, uid)
        if not user or user.deleted_at:
            return []
        user.last_seen = now()
        db.commit()
        return peers(db, uid) if user.show_presence else []


class Hub:
    def __init__(self):
        self.connections: dict[int, set[WebSocket]] = defaultdict(set)
        self.locks: dict[WebSocket, asyncio.Lock] = {}
        self.tokens: dict[WebSocket, str] = {}

    def online(self, uid):
        return bool(self.connections.get(uid))

    async def connect(self, uid, ws, token):
        await ws.accept()
        self.connections[uid].add(ws)
        self.locks[ws] = asyncio.Lock()
        self.tokens[ws] = token

    def disconnect(self, uid, ws):
        self.connections[uid].discard(ws)
        self.locks.pop(ws, None)
        self.tokens.pop(ws, None)
        if not self.connections[uid]:
            self.connections.pop(uid, None)

    async def close_token(self, token):
        for uid, sockets in list(self.connections.items()):
            for ws in list(sockets):
                if self.tokens.get(ws) == token:
                    try:
                        await ws.close(code=1008)
                    except (RuntimeError, WebSocketDisconnect):
                        pass
                    self.disconnect(uid, ws)

    async def emit(self, user_ids, event):
        targets = [(uid, ws) for uid in set(user_ids) for ws in list(self.connections.get(uid, ()))]
        async def send(uid, ws):
            try:
                # The synchronous SQLAlchemy session is confined to a worker thread.
                if not await run_in_threadpool(token_valid, self.tokens.get(ws)):
                    await ws.close(code=1008)
                    self.disconnect(uid, ws)
                    return
                lock = self.locks.get(ws)
                if lock:
                    async with lock:
                        await asyncio.wait_for(ws.send_json(event), timeout=3)
            except (RuntimeError, WebSocketDisconnect, OSError, TimeoutError):
                self.disconnect(uid, ws)
        await asyncio.gather(*(send(uid, ws) for uid, ws in targets))


hub = Hub()


def allowed_origin(origin: str | None):
    configured = set(os.environ.get("APP_ORIGINS", "http://localhost:5173,http://localhost:8080").split(","))
    return origin in configured


async def socket_handler(ws: WebSocket):
    # Browsers automatically attach cookies; cross-site sockets must be rejected.
    if not allowed_origin(ws.headers.get("origin")):
        await ws.close(code=1008)
        return
    token = ws.cookies.get(COOKIE)
    auth = await run_in_threadpool(socket_identity, token)
    if auth is None:
        await ws.close(code=1008)
        return
    uid, show_presence, related = auth
    was_online = hub.online(uid)
    await hub.connect(uid, ws, token)
    if not was_online and show_presence:
        await hub.emit(related, {"type": "presence", "user_id": uid})
    last_typing = {}
    try:
        while True:
            try:
                event = await asyncio.wait_for(ws.receive_json(), timeout=45)
            except (TimeoutError, ValueError):
                await ws.close(code=1008)
                break
            if not isinstance(event, dict):
                continue
            if event.get("type") == "typing" and type(event.get("chat_id")) is int:
                cid = event["chat_id"]
                current = asyncio.get_running_loop().time()
                if current - last_typing.get(cid, -10) < 1:
                    continue
                last_typing[cid] = current
                ids = await run_in_threadpool(typing_recipients, token, uid, cid)
                if ids is None:
                    await ws.close(code=1008)
                    break
                await hub.emit(ids, {"type":"typing", "chat_id": cid, "user_id": uid})
            else:
                if not await run_in_threadpool(token_valid, token):
                    await ws.close(code=1008)
                    break
                if event.get("type") == "ping":
                    await hub.emit([uid], {"type": "pong"})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.disconnect(uid, ws)
        if not hub.online(uid):
            related = await run_in_threadpool(offline_presence, uid)
            if related:
                await hub.emit(related, {"type": "presence", "user_id": uid})
