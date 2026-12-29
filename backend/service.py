from fastapi import HTTPException
from sqlalchemy import select, func
from models import Account, Chat, Membership, Message, Reaction, now
from realtime import hub

def utc(value):
    return value.isoformat(timespec="milliseconds") + "Z" if value else None

def public_user(user, presence=False):
    data = {"id": user.id, "username": user.username, "display_name": user.display_name, "public_key": user.public_key}
    if presence and user.show_presence:
        data.update(online=hub.online(user.id), last_seen=utc(user.last_seen))
    return data

def self_user(user):
    return {**public_user(user), "encrypted_private_key": user.encrypted_private_key, "show_presence": user.show_presence}

def get_chat(db, cid, uid, lock=False):
    query = select(Chat).where(Chat.id == cid, Chat.deleted_at.is_(None))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    chat = db.scalar(query)
    if not chat:
        raise HTTPException(404, "Chat not found.")
    member = db.scalar(select(Membership).where(Membership.chat_id == cid, Membership.user_id == uid, Membership.active).execution_options(populate_existing=True))
    if not member:
        raise HTTPException(404, "Chat not found.")
    return chat, member

def members(db, cid):
    return list(db.scalars(select(Membership).where(Membership.chat_id == cid, Membership.active).order_by(Membership.user_id)))

def member_ids(db, cid):
    return [m.user_id for m in members(db, cid)]

def serial_member(db, membership):
    return {**public_user(db.get(Account, membership.user_id), presence=True), "role": membership.role, "joined_at": utc(membership.joined_at), "joined_after_id": membership.joined_after_id}

def last_id(db, cid):
    return db.scalar(select(func.max(Message.id)).where(Message.chat_id == cid)) or 0

def add_membership(db, chat, user_id, role="member", boundary=0):
    member = db.scalar(select(Membership).where(Membership.chat_id == chat.id, Membership.user_id == user_id))
    if member and member.active:
        raise HTTPException(409, "Already a member.")
    if not member:
        member = Membership(chat_id=chat.id, user_id=user_id)
        db.add(member)
    member.role = role
    member.active = True
    member.joined_at = now()
    member.left_at = None
    member.joined_after_id = boundary
    member.last_read_id = boundary
    member.last_delivered_id = boundary
    return member

def event_message(db, chat, text):
    db.add(Message(chat_id=chat.id, kind="system", content=text, revision=chat.revision))

def require_group(chat):
    if chat.kind != "group":
        raise HTTPException(400, "Only available for groups.")

def require_admin(member):
    if member.role not in ("owner", "admin"):
        raise HTTPException(403, "Group administrator required.")

def require_owner(member):
    if member.role != "owner":
        raise HTTPException(403, "Group owner required.")

def visible_message(db, chat, member, mid):
    msg = db.scalar(select(Message).where(Message.id == mid, Message.chat_id == chat.id, Message.id > member.joined_after_id))
    if not msg:
        raise HTTPException(404, "Message not found.")
    return msg

def serialize_message(db, msg, member, active_members):
    eligible = [m for m in active_members if m.user_id != msg.sender_id and msg.id > m.joined_after_id]
    sender = db.get(Account, msg.sender_id) if msg.sender_id else None
    reactions = []
    if not msg.deleted_at:
        reactions = [{"user_id": r.user_id, "emoji": r.emoji} for r in db.scalars(select(Reaction).where(Reaction.message_id == msg.id))]
    return {
        "id": msg.id, "client_id": msg.client_id, "chat_id": msg.chat_id,
        "sender_id": msg.sender_id, "sender_name": sender.display_name if sender else None,
        "sender_public_key": sender.public_key if sender else None,
        "kind": msg.kind, "content": msg.content if not msg.deleted_at else "",
        "has_attachment": msg.has_attachment and not msg.deleted_at,
        "reply_to_id": msg.reply_to_id if msg.reply_to_id and msg.reply_to_id > member.joined_after_id else None,
        "revision": msg.revision, "created_at": utc(msg.created_at),
        "edited_at": utc(msg.edited_at), "deleted_at": utc(msg.deleted_at), "reactions": reactions,
        "receipts": {"total": len(eligible), "delivered": sum(m.last_delivered_id >= msg.id for m in eligible), "read": sum(m.last_read_id >= msg.id for m in eligible)} if msg.sender_id == member.user_id else None,
    }

def chat_summary(db, chat, member, detail=False):
    active = members(db, chat.id)
    others = [m for m in active if m.user_id != member.user_id]
    other = db.get(Account, others[0].user_id) if chat.kind == "direct" and others else None
    last = db.scalar(select(Message).where(Message.chat_id == chat.id, Message.id > member.joined_after_id).order_by(Message.id.desc()).limit(1))
    unread = db.scalar(select(func.count(Message.id)).where(Message.chat_id == chat.id, Message.id > max(member.last_read_id, member.joined_after_id), Message.sender_id != member.user_id, Message.deleted_at.is_(None))) or 0
    data = {"id": chat.id, "kind": chat.kind, "name": chat.name if chat.kind == "group" else other.display_name if other else "Deleted user",
            "role": member.role, "revision": chat.revision, "joined_after_id": member.joined_after_id, "member_count": len(active),
            "unread": unread, "last_message": serialize_message(db, last, member, active) if last else None, "created_at": utc(chat.created_at),
            "peer": public_user(other, presence=True) if other else None}
    if detail:
        data["members"] = [serial_member(db, m) for m in active]
    return data
