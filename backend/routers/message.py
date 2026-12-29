import base64
import binascii
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from auth import get_current_user
from database import get_db
from models import Account, Message, Reaction, now
from schemas import Send, Edit, Receipt, React
from service import get_chat, members, member_ids, serialize_message, visible_message
from realtime import hub
from push import notify_users

router = APIRouter(prefix="/chats")

def ciphertext(value):
    if not value.startswith("-----BEGIN PGP MESSAGE-----") or not value.rstrip().endswith("-----END PGP MESSAGE-----"):
        raise HTTPException(422, "Expected an encrypted OpenPGP message.")
    return value

def check_revision(chat, revision):
    if chat.revision != revision:
        raise HTTPException(409, "Group membership changed. Refresh and retry.")

def changed(background: BackgroundTasks, db, cid, kind="messages", **extra):
    background.add_task(hub.emit, member_ids(db, cid), {"type":kind, "chat_id":cid, **extra})

@router.get("/{cid}/messages")
def history(cid: int, before: int | None=None, limit: int=Query(default=40, ge=1, le=100), user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id)
    query = select(Message).where(Message.chat_id == cid, Message.id > member.joined_after_id)
    if before is not None:
        query = query.where(Message.id < before)
    rows = list(db.scalars(query.order_by(Message.id.desc()).limit(limit+1)))
    more = len(rows) > limit
    rows = rows[:limit]
    active = members(db, cid)
    return {"messages": [serialize_message(db, msg, member, active) for msg in reversed(rows)], "next_before": rows[-1].id if more else None}

@router.post("/{cid}/messages", status_code=201)
def send(cid: int, data: Send, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    duplicate = db.scalar(select(Message).where(Message.chat_id == cid, Message.sender_id == user.id, Message.client_id == data.client_id))
    if duplicate:
        if duplicate.id <= member.joined_after_id:
            raise HTTPException(409, "Message belongs to a previous membership.")
        return serialize_message(db, duplicate, member, members(db, cid))
    check_revision(chat, data.revision)
    active = members(db, cid)
    if chat.kind == "direct" and len(active) != 2:
        raise HTTPException(409, "This conversation is read-only.")
    if any(not db.get(Account, m.user_id).public_key for m in active):
        raise HTTPException(409, "All participants must set up their encryption keys.")
    if data.reply_to_id is not None:
        visible_message(db, chat, member, data.reply_to_id)
    attachment = None
    if data.attachment:
        try:
            attachment = base64.b64decode(data.attachment, validate=True)
        except (ValueError, binascii.Error):
            raise HTTPException(422, "Invalid encrypted attachment.")
        if len(attachment) > 9 * 1024 * 1024:
            raise HTTPException(413, "Attachment too large.")
    msg = Message(chat_id=cid, sender_id=user.id, client_id=data.client_id, content=ciphertext(data.ciphertext),
                  revision=chat.revision, attachment=attachment, has_attachment=attachment is not None, reply_to_id=data.reply_to_id)
    db.add(msg)
    db.flush()
    # Sender has received their own message, but not necessarily read prior messages.
    member.last_delivered_id = max(member.last_delivered_id, msg.id)
    db.commit()
    result = serialize_message(db, msg, member, active)
    changed(background, db, cid, new_message=True, sender_id=user.id, message_id=msg.id)
    background.add_task(notify_users, cid, [m.user_id for m in active if m.user_id != user.id and not hub.online(m.user_id)])
    return result

@router.patch("/{cid}/messages/{mid}")
def edit(cid: int, mid: int, data: Edit, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    msg = visible_message(db, chat, member, mid)
    if msg.sender_id != user.id or msg.deleted_at or msg.kind != "encrypted":
        raise HTTPException(403, "This message cannot be edited.")
    check_revision(chat, data.revision)
    if msg.revision != chat.revision:
        raise HTTPException(409, "Messages cannot be edited after membership changes.")
    msg.content = ciphertext(data.ciphertext)
    msg.edited_at = now()
    db.commit()
    changed(background, db, cid)
    return serialize_message(db, msg, member, members(db, cid))

@router.delete("/{cid}/messages/{mid}")
def delete_message(cid: int, mid: int, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    msg = visible_message(db, chat, member, mid)
    if msg.sender_id != user.id or msg.kind == "system":
        raise HTTPException(403, "Only the sender can delete this message.")
    if not msg.deleted_at:
        msg.deleted_at = now()
        msg.content = ""
        msg.attachment = None
        msg.has_attachment = False
        for reaction in db.scalars(select(Reaction).where(Reaction.message_id == mid)):
            db.delete(reaction)
        db.commit()
        changed(background, db, cid)
    return {"ok": True}

@router.get("/{cid}/messages/{mid}/attachment")
def attachment(cid: int, mid: int, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id)
    msg = visible_message(db, chat, member, mid)
    if not msg.has_attachment or msg.deleted_at:
        raise HTTPException(404, "Attachment not found.")
    return Response(msg.attachment, media_type="application/octet-stream", headers={"Cache-Control":"no-store", "Content-Disposition":"attachment; filename=encrypted.pgp"})

@router.put("/{cid}/messages/{mid}/reaction")
def react(cid: int, mid: int, data: React, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    msg = visible_message(db, chat, member, mid)
    if msg.deleted_at or msg.kind == "system":
        raise HTTPException(409, "Cannot react to this message.")
    reaction = db.scalar(select(Reaction).where(Reaction.message_id == mid, Reaction.user_id == user.id, Reaction.emoji == data.emoji))
    if data.active and not reaction:
        db.add(Reaction(message_id=mid, user_id=user.id, emoji=data.emoji))
    elif not data.active and reaction:
        db.delete(reaction)
    db.commit()
    changed(background, db, cid)
    return {"ok": True}

@router.put("/{cid}/receipt")
def receipt(cid: int, data: Receipt, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    visible_message(db, chat, member, data.message_id)
    delivered = max(member.last_delivered_id, data.message_id)
    read = max(member.last_read_id, data.message_id) if data.read else member.last_read_id
    if (delivered, read) != (member.last_delivered_id, member.last_read_id):
        member.last_delivered_id, member.last_read_id = delivered, read
        db.commit()
        changed(background, db, cid, "receipt")
    return {"ok": True}
