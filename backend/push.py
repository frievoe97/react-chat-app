import os
import json
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB
from pywebpush import webpush, WebPushException
from database import get_db, SessionLocal
from auth import get_current_user
from models import Account, PushSubscription, Membership, Chat
from schemas import Push

router = APIRouter(prefix="/push")

def valid_endpoint(endpoint):
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname or ""
        return (parts.scheme == "https" and parts.port in (None, 443) and not parts.username and not parts.password and not parts.fragment
                and (host in {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"} or host.endswith(".notify.windows.com") or host.endswith(".push.apple.com")))
    except ValueError:
        return False

@router.get("/config")
def config(user: Account=Depends(get_current_user)):
    return {"public_key": os.getenv("VAPID_PUBLIC_KEY") if os.getenv("VAPID_PRIVATE_KEY") and os.getenv("VAPID_SUBJECT") else None}

@router.post("/subscribe")
def subscribe(data: Push, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    if not valid_endpoint(data.endpoint):
        raise HTTPException(422, "Unsupported push service.")
    # Serialize same-account subscriptions with account deletion. The unique
    # endpoint constraint is the final arbiter when two accounts race.
    account = db.scalar(select(Account).where(Account.id == user.id).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not account or account.deleted_at:
        raise HTTPException(401, "Please sign in.")
    lookup = select(PushSubscription).where(PushSubscription.endpoint == data.endpoint).with_for_update()
    existing = db.scalar(lookup)
    if existing is None:
        db.add(PushSubscription(user_id=user.id, endpoint=data.endpoint, p256dh=data.keys.p256dh, auth=data.keys.auth))
        try:
            db.commit()
            return {"ok": True}
        except IntegrityError:
            db.rollback()
            existing = db.scalar(lookup)
            if existing is None:
                raise
    if existing.user_id != user.id:
        raise HTTPException(409, "Unsubscribe the previous account first.")
    existing.p256dh = data.keys.p256dh
    existing.auth = data.keys.auth
    db.commit()
    return {"ok": True}

@router.delete("/subscribe")
def unsubscribe(data: Push, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    db.execute(delete(PushSubscription).where(PushSubscription.endpoint == data.endpoint, PushSubscription.user_id == user.id))
    db.commit()
    return {"ok": True}

def notify_users(chat_id, user_ids):
    key, subject = os.getenv("VAPID_PRIVATE_KEY"), os.getenv("VAPID_SUBJECT")
    if not key or not subject:
        return
    with SessionLocal() as db:
        active = select(Membership.user_id).join(Chat).where(Membership.chat_id == chat_id, Membership.active, Chat.deleted_at.is_(None))
        subs = list(db.scalars(select(PushSubscription).where(PushSubscription.user_id.in_(user_ids), PushSubscription.user_id.in_(active))))
        for sub in subs:
            if not valid_endpoint(sub.endpoint):
                continue
            try:
                webpush(subscription_info={"endpoint":sub.endpoint,"keys":{"p256dh":sub.p256dh,"auth":sub.auth}}, data=json.dumps({"title":"Messages", "body":"You have a new message."}), vapid_private_key=key, vapid_claims={"sub":subject}, timeout=5, ttl=60)
            except WebPushException as error:
                if error.response is not None and error.response.status_code in (404, 410):
                    db.delete(sub)
            except Exception:
                # A failed notification must not invalidate committed messages.
                continue
        db.commit()
