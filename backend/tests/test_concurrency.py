"""Real PostgreSQL locking tests; SQLite is intentionally not a substitute."""
from fixtures_data import TEST_LOGIN_PASSWORD
import asyncio
import httpx
import pytest
from sqlalchemy import select
from database import engine, SessionLocal
from main import app
from models import Membership, Message
from test_groups import group
from test_group_boundaries import cipher

pytestmark=pytest.mark.skipif(engine.dialect.name!="postgresql",reason="Requires PostgreSQL row-level locks")


def run_concurrently(*operations):
    async def execute():
        async def call(client,method,path,body):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://testserver",cookies=client.cookies) as http:
                return await http.request(method,path,json=body)
        return await asyncio.wait_for(asyncio.gather(*(call(*op) for op in operations)),timeout=15)
    return asyncio.run(execute())


def test_parallel_add_same_member_changes_revision_once(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}/members"
    responses=run_concurrently(*[(alice,"POST",path,{"user_id":c}) for _ in range(5)])
    assert sorted(r.status_code for r in responses)==[200,409,409,409,409]
    chat=alice.get(f"/api/chats/{cid}").json()
    assert chat["member_count"]==3 and chat["revision"]==2
    with SessionLocal() as db:
        assert len(db.scalars(select(Membership).where(Membership.chat_id==cid,Membership.user_id==c)).all())==1


def test_parallel_duplicate_send_creates_one_message(accounts):
    (alice,bob,_,_),(a,b,_,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}/messages"
    body={"client_id":"same-msg-id","revision":1,"ciphertext":cipher()}
    responses=run_concurrently(*[(alice,"POST",path,body) for _ in range(6)])
    assert all(r.status_code==201 for r in responses)
    assert len({r.json()["id"] for r in responses})==1
    with SessionLocal() as db:
        assert len(db.scalars(select(Message).where(Message.chat_id==cid,Message.kind=="encrypted")).all())==1


def test_send_racing_member_removal_has_consistent_history(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b,c])
    path=f"/api/chats/{cid}"
    body={"client_id":"racing-msg","revision":1,"ciphertext":cipher()}
    remove,send=run_concurrently((alice,"DELETE",path+f"/members/{b}",None),(bob,"POST",path+"/messages",body))
    assert remove.status_code==200
    assert send.status_code in (201,404)
    assert bob.get(path+"/messages").status_code==404
    assert alice.get(path).json()["revision"]==2
    visible=charlie.get(path+"/messages").json()["messages"]
    encrypted=[m for m in visible if m["kind"]=="encrypted"]
    if send.status_code==201:
        assert len(encrypted)==1 and encrypted[0]["revision"]==1
        assert encrypted[0]["id"]<visible[-1]["id"]  # message precedes removal event
    else:
        assert encrypted==[]


def test_transfer_racing_voluntary_leave_preserves_one_owner(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b,c])
    path=f"/api/chats/{cid}"
    transfer,leave=run_concurrently((alice,"POST",path+"/owner",{"user_id":b}),(bob,"DELETE",path+f"/members/{b}",None))
    assert (transfer.status_code,leave.status_code) in [(200,409),(400,200)]
    owners=[m["id"] for m in alice.get(path).json()["members"] if m["role"]=="owner"]
    assert owners==([b] if transfer.status_code==200 else [a])


def test_add_racing_account_deletion_never_leaves_deleted_active_member(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}"
    add,delete=run_concurrently((alice,"POST",path+"/members",{"user_id":c}),(charlie,"DELETE","/api/me",{"password":TEST_LOGIN_PASSWORD}))
    assert delete.status_code==200
    assert add.status_code in (200,404)
    assert c not in [m["id"] for m in alice.get(path).json()["members"]]
    assert charlie.get(path).status_code==401


def test_concurrent_push_subscription_cannot_be_stolen(accounts):
    from test_realtime_push import subscription
    from models import PushSubscription
    (alice,bob,_,_),(a,b,_,_)=accounts
    data=subscription("racing")
    path="/api/push/subscribe"
    results=run_concurrently((alice,"POST",path,data),(bob,"POST",path,data))
    assert sorted(result.status_code for result in results)==[200,409]
    winner=alice if results[0].status_code==200 else bob
    winner_id=a if winner is alice else b
    results=run_concurrently(*[(winner,"POST",path,data) for _ in range(4)])
    assert all(result.status_code==200 for result in results)
    with SessionLocal() as db:
        rows=db.scalars(select(PushSubscription)).all()
        assert len(rows)==1 and rows[0].user_id==winner_id
