from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB
from auth import get_current_user
from database import get_db
from models import Account, Chat, Membership, now
from schemas import NewChat, AddMember, Role, Rename
from service import get_chat, members, member_ids, add_membership, last_id, event_message, require_group, require_admin, require_owner, chat_summary
from realtime import hub

router = APIRouter(prefix="/chats")

def changed(background: BackgroundTasks, ids, cid, **extra):
    background.add_task(hub.emit, ids, {"type": "chat_changed", "chat_id": cid, **extra})

def target_user(db, uid):
    target = db.scalar(select(Account).where(Account.id == uid).with_for_update(key_share=True).execution_options(populate_existing=True))
    if not target or target.deleted_at:
        raise HTTPException(404, "User not found.")
    if not target.public_key:
        raise HTTPException(409, "This user has not set up encryption yet.")
    return target

@router.get("")
def list_chats(user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    rows = db.execute(select(Chat, Membership).join(Membership).where(Membership.user_id == user.id, Membership.active, Chat.deleted_at.is_(None)))
    result = [chat_summary(db, chat, member) for chat, member in rows]
    return sorted(result, key=lambda x: (x["last_message"] or {}).get("created_at", x["created_at"]), reverse=True)

@router.post("", status_code=201)
def create_chat(data: NewChat, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    ids = list(dict.fromkeys(uid for uid in data.member_ids if uid != user.id))
    if data.kind == "direct" and len(ids) != 1:
        raise HTTPException(422, "Choose one person.")
    if data.kind == "group" and not (data.name or "").strip():
        raise HTTPException(422, "Group name required.")
    # Lock accounts in deterministic order to avoid reverse direct-chat deadlocks.
    for uid in sorted([user.id, *ids]):
        target_user(db, uid)
    direct_key = ":".join(map(str, sorted([user.id, *ids]))) if data.kind == "direct" else None
    if direct_key:
        existing = db.scalar(select(Chat).where(Chat.direct_key == direct_key, Chat.deleted_at.is_(None)))
        if existing:
            chat, member = get_chat(db, existing.id, user.id)
            return chat_summary(db, chat, member, True)
    chat = Chat(kind=data.kind, name=data.name.strip() if data.kind == "group" else None, direct_key=direct_key)
    db.add(chat)
    try:
        db.flush()
        add_membership(db, chat, user.id, "owner" if data.kind == "group" else "member")
        for uid in ids:
            add_membership(db, chat, uid)
        if data.kind == "group":
            event_message(db, chat, f"{user.display_name} created the group.")
        db.commit()
    except IntegrityError:
        db.rollback()
        if direct_key:
            existing = db.scalar(select(Chat).where(Chat.direct_key == direct_key, Chat.deleted_at.is_(None)))
            if existing:
                chat, member = get_chat(db, existing.id, user.id)
                return chat_summary(db, chat, member, True)
        raise
    changed(background, [user.id, *ids], chat.id)
    chat, member = get_chat(db, chat.id, user.id)
    return chat_summary(db, chat, member, True)

@router.get("/{cid}")
def detail(cid: int, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id)
    return chat_summary(db, chat, member, True)

@router.patch("/{cid}")
def rename(cid: int, data: Rename, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    require_group(chat)
    require_admin(member)
    if not data.name.strip():
        raise HTTPException(422, "Group name required.")
    chat.name = data.name.strip()
    event_message(db, chat, f"{user.display_name} renamed the group.")
    ids = member_ids(db, cid)
    db.commit()
    changed(background, ids, cid)
    return {"ok": True}

@router.post("/{cid}/members")
def add(cid: int, data: AddMember, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    # First check access without locking. Account deletion follows account ->
    # chat lock order, so acquire the target account before the chat and then
    # repeat authorization under the chat lock.
    chat, member = get_chat(db, cid, user.id)
    require_group(chat)
    require_admin(member)
    target = target_user(db, data.user_id)
    chat, member = get_chat(db, cid, user.id, True)
    require_group(chat)
    require_admin(member)
    if len(members(db, cid)) >= 50:
        raise HTTPException(409, "Group limit is 50 members.")
    add_membership(db, chat, target.id, boundary=last_id(db, cid))
    chat.revision += 1
    event_message(db, chat, f"{user.display_name} added {target.display_name}.")
    db.commit()
    changed(background, member_ids(db, cid), cid)
    return {"ok": True}

@router.patch("/{cid}/members/{uid}")
def role(cid: int, uid: int, data: Role, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    require_group(chat)
    require_owner(member)
    target = next((m for m in members(db, cid) if m.user_id == uid), None)
    if not target or target.role == "owner":
        raise HTTPException(400, "Cannot change this member's role.")
    target.role = data.role
    db.commit()
    changed(background, member_ids(db, cid), cid)
    return {"ok": True}

@router.post("/{cid}/owner")
def transfer(cid: int, data: AddMember, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    require_group(chat)
    require_owner(member)
    target = next((m for m in members(db, cid) if m.user_id == data.user_id and m.user_id != user.id), None)
    if not target:
        raise HTTPException(400, "Choose another active member.")
    member.role = "admin"
    target.role = "owner"
    event_message(db, chat, f"{db.get(Account, target.user_id).display_name} is now the group owner.")
    db.commit()
    changed(background, member_ids(db, cid), cid)
    return {"ok": True}

@router.delete("/{cid}/members/{uid}")
def remove(cid: int, uid: int, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    require_group(chat)
    target = next((m for m in members(db, cid) if m.user_id == uid), None)
    if not target:
        raise HTTPException(404, "Member not found.")
    if target.role == "owner":
        raise HTTPException(409, "The owner must transfer ownership before leaving.")
    if uid != user.id:
        require_admin(member)
        if member.role == "admin" and target.role != "member":
            raise HTTPException(403, "Administrators can only remove regular members.")
    target.active = False
    target.left_at = now()
    chat.revision += 1
    name = db.get(Account, uid).display_name
    event_message(db, chat, f"{name} left the group." if uid == user.id else f"{user.display_name} removed {name}.")
    db.commit()
    changed(background, member_ids(db, cid), cid)
    background.add_task(hub.emit, [uid], {"type": "chat_removed", "chat_id": cid})
    return {"ok": True}

@router.delete("/{cid}")
def delete_group(cid: int, background: BackgroundTasks, user: Account=Depends(get_current_user), db: DB=Depends(get_db, scope="function")):
    chat, member = get_chat(db, cid, user.id, True)
    require_group(chat)
    require_owner(member)
    ids = member_ids(db, cid)
    chat.deleted_at = now()
    chat.revision += 1
    for m in members(db, cid):
        m.active = False
        m.left_at = now()
    db.commit()
    background.add_task(hub.emit, ids, {"type": "chat_removed", "chat_id": cid})
    return {"ok": True}
