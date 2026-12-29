"""Realtime isolation and Web Push behaviour without contacting external services."""
import json
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from sqlalchemy import select
from auth import COOKIE
from database import SessionLocal
from main import app
from models import PushSubscription
import push
from test_groups import group, send


def headers(client):
    return {"origin":"http://testserver","cookie":f"{COOKIE}={client.cookies[COOKIE]}"}


def test_websocket_delivers_events_only_to_current_members(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b])
    for client,name in [(alice,"Alice"),(bob,"Bob"),(charlie,"Charlie")]:
        assert client.patch("/api/me",json={"display_name":name,"show_presence":False}).status_code==200
    # All test sockets use one ASGI event loop, just like the production hub.
    with TestClient(app) as shared:
        with shared.websocket_connect("/ws",headers=headers(alice)) as sa, shared.websocket_connect("/ws",headers=headers(bob)) as sb, shared.websocket_connect("/ws",headers=headers(charlie)) as sc:
            sa.send_json({"type":"typing","chat_id":cid})
            assert sb.receive_json()=={"type":"typing","chat_id":cid,"user_id":a}
            sc.send_json({"type":"ping"})
            assert sc.receive_json()=={"type":"pong"}

            sc.send_json({"type":"typing","chat_id":cid})
            sc.send_json({"type":"ping"})
            assert sc.receive_json()=={"type":"pong"}
            sb.send_json({"type":"ping"})
            assert sb.receive_json()=={"type":"pong"}

            result=shared.delete(f"/api/chats/{cid}/members/{b}",headers=headers(alice))
            assert result.status_code==200
            assert sa.receive_json()=={"type":"chat_changed","chat_id":cid}
            assert sb.receive_json()=={"type":"chat_removed","chat_id":cid}
            sb.send_json({"type":"typing","chat_id":cid})
            sb.send_json({"type":"ping"})
            assert sb.receive_json()=={"type":"pong"}
            sa.send_json({"type":"ping"})
            assert sa.receive_json()=={"type":"pong"}

            message=send_request(shared,alice,cid)
            event=sa.receive_json()
            assert event=={"type":"messages","chat_id":cid,"new_message":True,"sender_id":a,"message_id":message["id"]}
            for socket in (sb,sc):
                socket.send_json({"type":"ping"})
                assert socket.receive_json()=={"type":"pong"}


def send_request(shared,client,cid):
    from test_group_boundaries import cipher
    r=shared.post(f"/api/chats/{cid}/messages",headers=headers(client),json={"client_id":"real-time-msg","revision":2,"ciphertext":cipher()})
    assert r.status_code==201
    return r.json()


def test_websocket_logout_closes_session(accounts):
    (alice,_,_,_),_=accounts
    assert alice.patch("/api/me",json={"display_name":"Alice","show_presence":False}).status_code==200
    with TestClient(app) as shared, shared.websocket_connect("/ws",headers=headers(alice)) as socket:
        socket.send_json({"type":"ping"})
        assert socket.receive_json()=={"type":"pong"}
        assert shared.post("/api/auth/logout",headers=headers(alice)).status_code==200
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code==1008


@pytest.mark.parametrize("endpoint",[
    "http://fcm.googleapis.com/send/123",
    "https://fcm.googleapis.com.evil.invalid/send/123",
    "https://fcm.googleapis.com@evil.invalid/send/123",
    "https://user@fcm.googleapis.com/send/123",
    "https://fcm.googleapis.com:444/send/123",
    "https://fcm.googleapis.com:bad/send/123",
    "https://fcm.googleapis.com/send/123#fragment",
    "https://127.0.0.1/secret",
    "https://[::1]/secret",
    "file:///etc/passwd",
    "https://[broken",
])
def test_push_rejects_non_allowlisted_destinations(endpoint):
    assert not push.valid_endpoint(endpoint)


@pytest.mark.parametrize("endpoint",[
    "https://fcm.googleapis.com/send/test",
    "https://updates.push.services.mozilla.com/wpush/v2/test",
    "https://web.push.apple.com/test",
    "https://example.push.apple.com/test",
    "https://example.notify.windows.com:443/test",
])
def test_supported_push_destinations(endpoint):
    assert push.valid_endpoint(endpoint)


def subscription(suffix):
    return {"endpoint":f"https://fcm.googleapis.com/send/{suffix}","keys":{"p256dh":"a"*88,"auth":"b"*24}}


def test_subscription_ownership_and_unsubscribe(accounts):
    (alice,bob,_,_),(a,b,_,_)=accounts
    sub=subscription("one")
    assert alice.post("/api/push/subscribe",json={**sub,"endpoint":"https://evil.invalid/anything"}).status_code==422
    assert alice.post("/api/push/subscribe",json=sub).status_code==200
    assert alice.post("/api/push/subscribe",json=sub).status_code==200
    assert bob.post("/api/push/subscribe",json=sub).status_code==409
    assert bob.request("DELETE","/api/push/subscribe",json=sub).status_code==200
    with SessionLocal() as db:
        rows=db.scalars(select(PushSubscription)).all()
        assert len(rows)==1 and rows[0].user_id==a
    assert alice.request("DELETE","/api/push/subscribe",json=sub).status_code==200
    assert bob.post("/api/push/subscribe",json=sub).status_code==200


def test_push_disabled_and_generic_notifications_only(accounts,monkeypatch):
    (alice,bob,charlie,david),(a,b,c,d)=accounts
    cid=group(alice,[b,c])
    for client,name in [(bob,"bob"),(charlie,"charlie"),(david,"david")]:
        assert client.post("/api/push/subscribe",json=subscription(name)).status_code==200
    monkeypatch.delenv("VAPID_PRIVATE_KEY",raising=False)
    monkeypatch.delenv("VAPID_SUBJECT",raising=False)
    assert alice.get("/api/push/config").json()=={"public_key":None}
    calls=[]
    monkeypatch.setattr(push,"webpush",lambda **kwargs:calls.append(kwargs))
    push.notify_users(cid,[b,c,d])
    assert not calls
    monkeypatch.setenv("VAPID_PRIVATE_KEY","mocked")
    monkeypatch.setenv("VAPID_PUBLIC_KEY","mocked-public")
    monkeypatch.setenv("VAPID_SUBJECT","mailto:test@example.invalid")
    assert alice.get("/api/push/config").json()=={"public_key":"mocked-public"}
    assert alice.delete(f"/api/chats/{cid}/members/{c}").status_code==200
    push.notify_users(cid,[b,c,d])
    assert len(calls)==1 and calls[0]["subscription_info"]["endpoint"]==subscription("bob")["endpoint"]
    assert json.loads(calls[0]["data"])=={"title":"Messages","body":"You have a new message."}


def test_push_expired_subscription_cleanup_and_network_failure(accounts,monkeypatch):
    (alice,bob,_,_),(a,b,_,_)=accounts
    cid=group(alice,[b])
    for suffix in ["gone","temporary","offline"]:
        assert bob.post("/api/push/subscribe",json=subscription(suffix)).status_code==200
    monkeypatch.setenv("VAPID_PRIVATE_KEY","mocked")
    monkeypatch.setenv("VAPID_SUBJECT","mailto:test@example.invalid")
    def fake_push(**kwargs):
        endpoint=kwargs["subscription_info"]["endpoint"]
        if endpoint.endswith("offline"):
            raise TimeoutError("simulated network error")
        raise push.WebPushException("simulated response",response=SimpleNamespace(status_code=410 if endpoint.endswith("gone") else 503))
    monkeypatch.setattr(push,"webpush",fake_push)
    assert send(alice,cid,1).status_code==201
    with SessionLocal() as db:
        assert {s.endpoint for s in db.scalars(select(PushSubscription))}=={subscription("temporary")["endpoint"],subscription("offline")["endpoint"]}
