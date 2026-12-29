from fixtures_data import TEST_LOGIN_PASSWORD
from fastapi.testclient import TestClient
from main import app
import base64

# Ciphertext placeholders test authorization and server envelope handling only.
# OpenPGP encryption/decryption is tested separately in the frontend.
def send(client, cid, revision, client_id="message-123", attachment=False, reply=None):
    data = {"client_id":client_id, "revision":revision, "ciphertext":"-----BEGIN PGP MESSAGE-----\n"+"x"*150+"\n-----END PGP MESSAGE-----", "reply_to_id":reply}
    if attachment:
        data["attachment"] = base64.b64encode(b"ciphertext").decode()
    return client.post(f"/api/chats/{cid}/messages",json=data)

def group(client, member_ids):
    result = client.post("/api/chats",json={"kind":"group","name":"Secret","member_ids":member_ids})
    assert result.status_code == 201, result.text
    return result.json()["id"]

def test_membership_history_and_permissions(accounts):
    (alice,bob,charlie,david),(a,b,c,d)=accounts
    cid=group(alice,[b])
    old=send(alice,cid,1,attachment=True).json()["id"]
    assert charlie.get(f"/api/chats/{cid}").status_code == 404
    assert charlie.get(f"/api/chats/{cid}/messages").status_code == 404
    assert charlie.get(f"/api/chats/{cid}/messages/{old}/attachment").status_code == 404
    assert charlie.get("/api/chats").json() == []
    assert charlie.post(f"/api/chats/{cid}/members",json={"user_id":c}).status_code == 404
    assert bob.post(f"/api/chats/{cid}/members",json={"user_id":c}).status_code == 403
    assert alice.post(f"/api/chats/{cid}/members",json={"user_id":c}).status_code == 200
    assert send(alice,cid,1,"message-stale").status_code == 409
    assert send(charlie,cid,2,"bad-reply-id",reply=old).status_code == 404
    second=send(alice,cid,2,"message-456",attachment=True).json()["id"]
    history=charlie.get(f"/api/chats/{cid}/messages").json()["messages"]
    assert old not in [m["id"] for m in history]
    assert second in [m["id"] for m in history]
    assert charlie.get(f"/api/chats/{cid}/messages/{old}/attachment").status_code == 404
    assert charlie.get(f"/api/chats/{cid}/messages/{second}/attachment").content == b"ciphertext"
    assert alice.delete(f"/api/chats/{cid}/members/{b}").status_code == 200
    assert bob.get(f"/api/chats/{cid}/messages").status_code == 404
    assert send(bob,cid,3,"message-789").status_code == 404
    assert bob.get(f"/api/chats/{cid}/messages/{second}/attachment").status_code == 404
    assert alice.post(f"/api/chats/{cid}/members",json={"user_id":b}).status_code == 200
    third=send(alice,cid,4,"message-999").json()["id"]
    assert [m["id"] for m in bob.get(f"/api/chats/{cid}/messages").json()["messages"] if m["kind"]=="encrypted"] == [third]
    assert bob.put(f"/api/chats/{cid}/receipt",json={"message_id":old,"read":True}).status_code == 404

def test_owner_admin_and_delete(accounts):
    (alice,bob,charlie,david),(a,b,c,d)=accounts
    cid=group(alice,[b,c])
    assert alice.delete(f"/api/chats/{cid}/members/{a}").status_code==409
    assert alice.patch(f"/api/chats/{cid}/members/{b}",json={"role":"admin"}).status_code==200
    assert bob.post(f"/api/chats/{cid}/members",json={"user_id":d}).status_code==200
    assert bob.post(f"/api/chats/{cid}/members",json={"user_id":d}).status_code==409
    assert bob.delete(f"/api/chats/{cid}/members/{a}").status_code==409
    assert bob.delete(f"/api/chats/{cid}/members/{c}").status_code==200
    assert bob.delete(f"/api/chats/{cid}").status_code==403
    assert alice.post(f"/api/chats/{cid}/owner",json={"user_id":b}).status_code==200
    assert alice.delete(f"/api/chats/{cid}/members/{a}").status_code==200
    assert bob.delete(f"/api/chats/{cid}").status_code==200
    assert david.get(f"/api/chats/{cid}").status_code==404
    assert bob.get("/api/chats").json()==[]

def test_direct_messages_receipts_and_idempotency(accounts):
    (alice,bob,charlie,_),(a,b,c,d)=accounts
    cid=alice.post("/api/chats",json={"kind":"direct","member_ids":[b]}).json()["id"]
    assert bob.post("/api/chats",json={"kind":"direct","member_ids":[a]}).json()["id"]==cid
    first=send(alice,cid,1).json()
    assert first["id"]==send(alice,cid,1).json()["id"]
    assert bob.put(f"/api/chats/{cid}/receipt",json={"message_id":first["id"],"read":True}).status_code==200
    result=alice.get(f"/api/chats/{cid}/messages").json()["messages"]
    assert len(result)==1 and result[0]["receipts"]["read"]==1
    assert charlie.get(f"/api/chats/{cid}/messages").status_code==404
    assert bob.delete(f"/api/chats/{cid}/messages/{first['id']}").status_code==403
    assert alice.delete(f"/api/chats/{cid}/messages/{first['id']}").status_code==200
    assert bob.get(f"/api/chats/{cid}/messages").json()["messages"][0]["content"]==""

def test_auth(accounts):
    (alice,bob,charlie,_),_=accounts
    assert TestClient(app).get("/api/me").status_code==401
    assert alice.patch("/api/me",json={"display_name":"X","show_presence":True},headers={"origin":"https://evil.example"}).status_code==403
    assert alice.post("/api/auth/logout").status_code==200
    assert alice.get("/api/me").status_code==401
    assert alice.post("/api/auth/login",json={"username":"alice","password":TEST_LOGIN_PASSWORD}).status_code==200
    assert alice.get("/api/me").json()["username"]=="alice"

def test_pagination_reactions_edit(accounts):
    (alice,bob,_,_),(a,b,c,d)=accounts
    cid=group(alice,[b])
    mid=send(alice,cid,1,"message-001").json()["id"]
    mid2=send(bob,cid,1,"message-002",reply=mid).json()["id"]
    assert bob.put(f"/api/chats/{cid}/messages/{mid}/reaction",json={"emoji":"👍","active":True}).status_code==200
    page=alice.get(f"/api/chats/{cid}/messages?limit=1").json()
    assert page["messages"][0]["id"]==mid2 and page["next_before"]==mid2
    old=alice.get(f"/api/chats/{cid}/messages?before={mid2}&limit=1").json()["messages"][0]
    assert old["id"]==mid and old["reactions"]==[{"user_id":b,"emoji":"👍"}]
    edit={"revision":1,"ciphertext":"-----BEGIN PGP MESSAGE-----\n"+"e"*150+"\n-----END PGP MESSAGE-----"}
    assert bob.patch(f"/api/chats/{cid}/messages/{mid}",json=edit).status_code==403
    assert alice.patch(f"/api/chats/{cid}/messages/{mid}",json=edit).status_code==200
    assert alice.post(f"/api/chats/{cid}/members",json={"user_id":c}).status_code==200
    assert alice.patch(f"/api/chats/{cid}/messages/{mid}",json={**edit,"revision":2}).status_code==409

def test_delete_account_ownership_and_history(accounts):
    (alice,bob,charlie,david),(a,b,c,d)=accounts
    cid=group(alice,[b])
    assert alice.delete("/api/me").status_code==422
    assert alice.request("DELETE","/api/me",json={"password":TEST_LOGIN_PASSWORD}).status_code==409
    mid=send(bob,cid,1).json()["id"]
    assert bob.request("DELETE","/api/me",json={"password":TEST_LOGIN_PASSWORD}).status_code==200
    assert bob.get("/api/me").status_code==401
    assert [m["id"] for m in alice.get(f"/api/chats/{cid}/messages").json()["messages"] if m["kind"]=="encrypted"]==[mid]
    assert alice.get(f"/api/chats/{cid}").json()["member_count"]==1

def test_websocket_auth_and_origin(accounts):
    from starlette.websockets import WebSocketDisconnect
    import pytest
    (alice,_,_,_),_=accounts
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect("/ws",headers={"origin":"http://testserver"}):
            pass
    with pytest.raises(WebSocketDisconnect):
        with alice.websocket_connect("/ws",headers={"origin":"https://untrusted.example"}):
            pass
    with alice.websocket_connect("/ws",headers={"origin":"http://testserver"}) as socket:
        socket.send_json({"type":"ping"})
        assert socket.receive_json()=={"type":"pong"}


def test_concurrent_idempotent_receipts_do_not_block_the_event_loop(accounts):
    import asyncio
    import httpx
    import pytest
    from database import engine
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL row-lock regression test")
    (alice,bob,_,_),(a,b,_,_)=accounts
    cid=group(alice,[b])
    mid=send(alice,cid,1).json()["id"]
    async def exercise():
        transport=httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport,base_url="http://testserver",cookies=bob.cookies) as client:
            # Mix no-op receipt requests (which acquire a row lock) with updates
            # and normal reads on one ASGI event loop.
            first=await client.put(f"/api/chats/{cid}/receipt",json={"message_id":mid,"read":True})
            assert first.status_code==200
            tasks=[client.put(f"/api/chats/{cid}/receipt",json={"message_id":mid,"read":bool(i%2)}) for i in range(12)]
            tasks += [client.get("/api/users?q=alice"),client.get(f"/api/chats/{cid}")]
            responses=await asyncio.wait_for(asyncio.gather(*tasks),timeout=10)
            assert all(response.status_code==200 for response in responses)
    asyncio.run(exercise())

def test_concurrent_direct_creation_has_one_conversation(accounts):
    import asyncio
    import httpx
    import pytest
    from database import engine
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL row-lock regression test")
    (alice,bob,_,_),(a,b,_,_)=accounts
    async def exercise():
        transport=httpx.ASGITransport(app=app)
        async with (
            httpx.AsyncClient(transport=transport,base_url="http://testserver",cookies=alice.cookies) as first,
            httpx.AsyncClient(transport=transport,base_url="http://testserver",cookies=bob.cookies) as second,
        ):
            left,right=await asyncio.wait_for(asyncio.gather(
                first.post("/api/chats",json={"kind":"direct","member_ids":[b]}),
                second.post("/api/chats",json={"kind":"direct","member_ids":[a]}),
            ),timeout=10)
            assert left.status_code==right.status_code==201
            assert left.json()["id"]==right.json()["id"]
    asyncio.run(exercise())
