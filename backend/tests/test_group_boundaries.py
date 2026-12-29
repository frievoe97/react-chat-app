"""Group lifecycle invariants and endpoint-level access-control matrix."""
from fixtures_data import TEST_LOGIN_PASSWORD
from database import SessionLocal
from models import Account
from test_groups import group, send

def cipher(ch="x"):
    return "-----BEGIN PGP MESSAGE-----\n" + ch*150 + "\n-----END PGP MESSAGE-----"

def assert_blocked(client, cid, mid, uid):
    """No endpoint may expose or change a chat for an outsider."""
    cases = [
        ("GET", "", None), ("GET", "/messages", None),
        ("GET", f"/messages/{mid}/attachment", None),
        ("PATCH", "", {"name":"Unauthorized"}),
        ("POST", "/members", {"user_id":uid}),
        ("PATCH", f"/members/{uid}", {"role":"admin"}),
        ("DELETE", f"/members/{uid}", None),
        ("POST", "/owner", {"user_id":uid}),
        ("DELETE", "", None),
        ("POST", "/messages", {"client_id":"outsider-1","revision":1,"ciphertext":cipher()}),
        ("PATCH", f"/messages/{mid}", {"revision":1,"ciphertext":cipher()}),
        ("DELETE", f"/messages/{mid}", None),
        ("PUT", f"/messages/{mid}/reaction", {"emoji":"👍","active":True}),
        ("PUT", "/receipt", {"message_id":mid,"read":True}),
    ]
    for method, suffix, body in cases:
        response = client.request(method,f"/api/chats/{cid}{suffix}",json=body)
        assert response.status_code == 404, (method,suffix,response.status_code,response.text)


def test_outsider_removed_and_deleted_group_access_matrix(accounts):
    (alice,bob,charlie,david),(a,b,c,d)=accounts
    cid=group(alice,[b])
    mid=send(alice,cid,1,attachment=True).json()["id"]
    assert_blocked(charlie,cid,mid,c)
    assert alice.delete(f"/api/chats/{cid}/members/{b}").status_code == 200
    assert_blocked(bob,cid,mid,b)
    assert alice.delete(f"/api/chats/{cid}").status_code == 200
    for client, uid in [(alice,a),(bob,b),(charlie,c)]:
        assert_blocked(client,cid,mid,uid)
        assert client.get("/api/chats").json() == []


def test_role_transitions_and_revision_invariants(accounts):
    (alice,bob,charlie,david),(a,b,c,d)=accounts
    cid=group(alice,[b,c,d])
    path=f"/api/chats/{cid}"
    assert charlie.patch(path,json={"name":"No"}).status_code == 403
    assert alice.patch(path,json={"name":" "}).status_code == 422
    assert alice.patch(path+"/members/"+str(a),json={"role":"member"}).status_code == 400
    assert alice.patch(path+"/members/"+str(b),json={"role":"owner"}).status_code == 422
    assert alice.post(path+"/owner",json={"user_id":a}).status_code == 400
    for uid in (b,c):
        assert alice.patch(path+f"/members/{uid}",json={"role":"admin"}).status_code == 200
    assert bob.patch(path,json={"name":" Renamed "}).status_code == 200
    assert charlie.delete(path+f"/members/{b}").status_code == 403
    assert david.delete(path+f"/members/{b}").status_code == 403
    assert bob.patch(path+f"/members/{d}",json={"role":"admin"}).status_code == 403
    assert bob.post(path+"/owner",json={"user_id":d}).status_code == 403
    assert alice.post(path+"/owner",json={"user_id":b}).status_code == 200
    detail=bob.get(path).json()
    assert detail["revision"] == 1 and detail["name"] == "Renamed"
    assert {m["id"]:m["role"] for m in detail["members"]} == {a:"admin",b:"owner",c:"admin",d:"member"}
    assert alice.delete(path).status_code == 403
    assert charlie.delete(path+f"/members/{c}").status_code == 200
    assert bob.patch(path+f"/members/{c}",json={"role":"admin"}).status_code == 400
    assert bob.post(path+"/owner",json={"user_id":c}).status_code == 400
    assert bob.post(path+"/members",json={"user_id":c}).status_code == 200
    assert charlie.get(path).json()["role"] == "member"
    assert bob.get(path).json()["revision"] == 3


def test_rejoin_resets_history_and_rejects_old_message_retry(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}"
    original=send(bob,cid,1,"original-msg",attachment=True).json()["id"]
    assert bob.delete(path+f"/members/{b}").status_code == 200
    missing=send(alice,cid,2,"during-absence").json()["id"]
    assert alice.post(path+"/members",json={"user_id":b}).status_code == 200
    current=send(alice,cid,3,"after-rejoin",reply=missing).json()
    assert current["reply_to_id"] == missing
    page=bob.get(path+"/messages").json()["messages"]
    assert original not in [m["id"] for m in page] and missing not in [m["id"] for m in page]
    assert next(m for m in page if m["id"]==current["id"])["reply_to_id"] is None
    assert bob.get(path+f"/messages?before={missing}").json() == {"messages":[],"next_before":None}
    assert send(bob,cid,3,"original-msg").status_code == 409
    assert bob.delete(path+f"/messages/{original}").status_code == 404
    assert bob.patch(path+f"/messages/{original}",json={"revision":3,"ciphertext":cipher()}).status_code == 404
    assert bob.put(path+f"/messages/{missing}/reaction",json={"emoji":"👍","active":True}).status_code == 404
    assert bob.get(path+f"/messages/{original}/attachment").status_code == 404
    assert bob.put(path+"/receipt",json={"message_id":missing,"read":True}).status_code == 404


def test_group_creation_validation_and_deduplication(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    for request in [
        {"kind":"direct","member_ids":[]}, {"kind":"direct","member_ids":[a]},
        {"kind":"direct","member_ids":[b,c]}, {"kind":"group","name":" "},
        {"kind":"group","name":"Too many","member_ids":[b]*50},
        {"kind":"channel","member_ids":[b]},
    ]:
        assert alice.post("/api/chats",json=request).status_code == 422
    assert alice.post("/api/chats",json={"kind":"group","name":"Unknown","member_ids":[987654]}).status_code == 404
    assert alice.get("/api/chats").json() == []
    response=alice.post("/api/chats",json={"kind":"group","name":" Group ","member_ids":[a,b,b]})
    assert response.status_code == 201
    assert response.json()["member_count"] == 2 and response.json()["name"] == "Group"


def test_group_limit_and_invalid_member(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}"
    # Seed synthetic public identities for boundary tests; no sign-in credentials required.
    with SessionLocal() as db:
        users=[Account(username=f"seed{i}",display_name=f"Seed {i}",password_hash="unusable",public_key="synthetic") for i in range(49)]
        unkeyed=Account(username="unkeyed",display_name="No keys",password_hash="unusable")
        db.add_all([*users,unkeyed])
        db.flush()
        ids=[u.id for u in users]
        no_key=unkeyed.id
        db.commit()
    assert alice.post(path+"/members",json={"user_id":no_key}).status_code == 409
    assert alice.post("/api/chats",json={"kind":"direct","member_ids":[no_key]}).status_code == 409
    assert alice.post(path+"/members",json={"user_id":987654}).status_code == 404
    for uid in ids[:48]:
        assert alice.post(path+"/members",json={"user_id":uid}).status_code == 200
    assert alice.get(path).json()["member_count"] == 50
    assert alice.post(path+"/members",json={"user_id":ids[-1]}).status_code == 409
    assert alice.get(path).json()["revision"] == 49


def test_direct_chat_is_not_a_group_and_deleted_peer_history_remains(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=alice.post("/api/chats",json={"kind":"direct","member_ids":[b]}).json()["id"]
    path=f"/api/chats/{cid}"
    mid=send(bob,cid,1,attachment=True).json()["id"]
    for method,suffix,data in [
        ("PATCH","",{"name":"new"}),("POST","/members",{"user_id":c}),
        ("DELETE",f"/members/{b}",None),("PATCH",f"/members/{b}",{"role":"admin"}),
        ("POST","/owner",{"user_id":b}),("DELETE","",None),
    ]:
        assert alice.request(method,path+suffix,json=data).status_code == 400
    assert bob.request("DELETE","/api/me",json={"password":TEST_LOGIN_PASSWORD}).status_code == 200
    assert alice.get(path).json()["member_count"] == 1
    assert alice.get(path).json()["name"] == "Deleted user"
    assert send(alice,cid,2,"read-only").status_code == 409
    assert alice.get(path+f"/messages/{mid}/attachment").content == b"ciphertext"
    assert alice.get(path+"/messages").json()["messages"][0]["sender_public_key"]
    assert alice.post("/api/chats",json={"kind":"direct","member_ids":[b]}).status_code == 404
