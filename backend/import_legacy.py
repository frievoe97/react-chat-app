"""Non-destructive, explicit import of the previous schema into a migrated database."""
import argparse
from collections import defaultdict
from sqlalchemy import MetaData, Table, select, inspect
from database import engine, SessionLocal
from models import Account, Chat, Membership, Message, now
from service import add_membership

def run(apply=False):
    required={"users","groups","group_memberships","messages"}
    if not required.issubset(inspect(engine).get_table_names()):
        raise RuntimeError("Legacy tables not found. Use the existing database after backing it up and running Alembic.")
    metadata=MetaData()
    users,groups,memberships,messages=[Table(name,metadata,autoload_with=engine) for name in ("users","groups","group_memberships","messages")]
    with SessionLocal() as db:
        if db.scalar(select(Account.id).limit(1)) or db.scalar(select(Chat.id).limit(1)):
            raise RuntimeError("Import requires empty new chat tables; it never merges or overwrites accounts.")
        mapping={}
        for old in db.execute(select(users).order_by(users.c.id)).mappings():
            user=Account(username=old["username"].lower(),display_name=old["full_name"] or old["username"],
                         password_hash=old["hashed_password"])
            db.add(user)
            db.flush()
            mapping[old["id"]]=user.id
        group_map={}
        membership_times={}
        raw_members=list(db.execute(select(memberships)).mappings())
        for old in db.execute(select(groups)).mappings():
            group_members=[m for m in raw_members if m["group_id"]==old["id"] and m["user_id"] in mapping]
            if not group_members:
                continue
            group_members.sort(key=lambda m:(m["joined_at"] or now(),m["id"]))
            chat=Chat(kind="group",name=old["name"] or "Imported group")
            db.add(chat)
            db.flush()
            group_map[old["id"]]=chat
            seen=set()
            for item in group_members:
                uid=mapping[item["user_id"]]
                if uid in seen:
                    continue
                member=add_membership(db,chat,uid,"owner" if not seen else "member")
                member.joined_at=item["joined_at"] or now()
                membership_times[(chat.id,uid)]=member
                seen.add(uid)
        direct_map={}
        imported=0
        by_chat=defaultdict(list)
        for old in db.execute(select(messages).order_by(messages.c.timestamp,messages.c.id)).mappings():
            sender=mapping.get(old["sender_id"])
            if not sender:
                continue
            if old["is_group_message"]:
                chat=group_map.get(old["receiver_id"])
                if not chat:
                    continue
            else:
                recipient=mapping.get(old["receiver_id"])
                if not recipient or sender==recipient:
                    continue
                pair=tuple(sorted((sender,recipient)))
                chat=direct_map.get(pair)
                if not chat:
                    chat=Chat(kind="direct",direct_key=":".join(map(str,pair)))
                    db.add(chat)
                    db.flush()
                    for uid in pair:
                        add_membership(db,chat,uid)
                    direct_map[pair]=chat
            message=Message(chat_id=chat.id,sender_id=sender,kind="legacy",content=old["content"] or "",
                            created_at=old["timestamp"] or now(),revision=chat.revision)
            db.add(message)
            db.flush()
            by_chat[chat.id].append((message.id,message.created_at))
            imported+=1
        db.flush()
        for member in db.scalars(select(Membership)):
            history=by_chat[member.chat_id]
            member.last_read_id=member.last_delivered_id=max((mid for mid,_ in history),default=0)
            if (member.chat_id,member.user_id) in membership_times:
                member.joined_after_id=max((mid for mid,stamp in history if stamp<member.joined_at),default=0)
        print(f"{len(mapping)} accounts, {len(group_map)} groups, {len(direct_map)} direct chats, {imported} messages.")
        if apply:
            db.commit()
            print("Imported. Legacy tables are unchanged. Old private keys were not copied.")
        else:
            db.rollback()
            print("Dry run rolled back. Run with --apply only after a backup.")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply",action="store_true",help="Commit the import instead of rolling it back")
    run(parser.parse_args().apply)
