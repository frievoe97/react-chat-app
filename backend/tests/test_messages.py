"""Message integrity at the HTTP envelope, receipt and attachment boundaries."""
from test_groups import group, send
from test_group_boundaries import cipher
from sqlalchemy import select
from database import SessionLocal
from models import Message, Reaction

def test_invalid_envelopes_do_not_create_messages(accounts):
    (alice,bob,_,_),(a,b,_,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}/messages"
    valid={"client_id":"valid-id","revision":1,"ciphertext":cipher()}
    for invalid,status in [
        ({"ciphertext":"plaintext"*30},422),({"ciphertext":cipher()[:-20]},422),
        ({"client_id":"too!"},422),({"revision":0},422),({"revision":2},409),
        ({"attachment":"Y2lwaGVydGV4dA=="},422),
        ({"sender_id":b},422),({"reply_to_id":987654},404),
    ]:
        assert alice.post(path,json={**valid,**invalid}).status_code == status
    assert all(m["kind"]=="system" for m in alice.get(path).json()["messages"])


def test_cross_chat_message_ids_cannot_be_used(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=group(alice,[b])
    other=group(alice,[c])
    mid=send(alice,other,1).json()["id"]
    path=f"/api/chats/{cid}"
    assert send(alice,cid,1,"cross-reply",reply=mid).status_code==404
    for method,suffix,data in [
        ("DELETE",f"/messages/{mid}",None),
        ("PATCH",f"/messages/{mid}",{"revision":1,"ciphertext":cipher()}),
        ("PUT",f"/messages/{mid}/reaction",{"emoji":"👍","active":True}),
        ("PUT","/receipt",{"message_id":mid,"read":True}),
    ]:
        assert alice.request(method,path+suffix,json=data).status_code==404


def test_receipts_unread_counts_and_out_of_order_updates(accounts):
    (alice,bob,charlie,_),(a,b,c,_)=accounts
    cid=alice.post("/api/chats",json={"kind":"direct","member_ids":[b]}).json()["id"]
    path=f"/api/chats/{cid}"
    first=send(alice,cid,1,"first-msg").json()["id"]
    last=send(alice,cid,1,"last-msg").json()["id"]
    assert bob.get(path).json()["unread"]==2
    assert alice.get(path).json()["unread"]==0
    assert bob.put(path+"/receipt",json={"message_id":last,"read":False}).status_code==200
    assert bob.get(path).json()["unread"]==2
    assert alice.get(path).json()["last_message"]["receipts"]=={"total":1,"delivered":1,"read":0}
    assert bob.put(path+"/receipt",json={"message_id":last,"read":True}).status_code==200
    assert bob.put(path+"/receipt",json={"message_id":first,"read":False}).status_code==200
    assert bob.get(path).json()["unread"]==0
    assert all(m["receipts"]=={"total":1,"delivered":1,"read":1} for m in alice.get(path+"/messages").json()["messages"])
    assert all(m["receipts"] is None for m in bob.get(path+"/messages").json()["messages"])


def test_reaction_replacement_delete_and_edit_lifecycle(accounts):
    (alice,bob,_,_),(a,b,_,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}/messages"
    mid=send(alice,cid,1).json()["id"]
    assert bob.get(f"{path}/{mid}/attachment").status_code==404
    for _ in range(2):
        assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"👍","active":True}).status_code==200
    assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"invalid","active":True}).status_code==422
    assert alice.put(f"{path}/{mid}/reaction",json={"emoji":"🎉","active":True}).status_code==200
    assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"❤️","active":True}).status_code==200
    assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"👍","active":False}).status_code==200
    assert {r["user_id"]:r["emoji"] for r in alice.get(path).json()["messages"][-1]["reactions"]}=={a:"🎉",b:"❤️"}
    assert alice.put(f"{path}/{mid}/reaction",json={"emoji":"🎉","active":False}).status_code==200
    for _ in range(2):
        assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"❤️","active":False}).status_code==200
    assert alice.get(path).json()["messages"][-1]["reactions"]==[]
    assert alice.patch(f"{path}/{mid}",json={"revision":1,"ciphertext":cipher("e")}).json()["edited_at"]
    assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"❤️","active":True}).status_code==200
    for _ in range(2):
        assert alice.delete(f"{path}/{mid}").status_code==200
    result=bob.get(path).json()["messages"][-1]
    assert result["deleted_at"] and result["content"]=="" and result["reactions"]==[]
    assert bob.get(f"{path}/{mid}/attachment").status_code==404
    assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"👍","active":True}).status_code==409
    assert alice.patch(f"{path}/{mid}",json={"revision":1,"ciphertext":cipher()}).status_code==403
    with SessionLocal() as db:
        assert db.get(Message,mid).attachment is None
        assert db.scalars(select(Reaction).where(Reaction.message_id==mid)).all()==[]


def test_system_messages_cannot_be_edited_deleted_or_reacted_to(accounts):
    (alice,bob,_,_),(a,b,_,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}/messages"
    mid=alice.get(path).json()["messages"][0]["id"]
    assert alice.patch(f"{path}/{mid}",json={"revision":1,"ciphertext":cipher()}).status_code==403
    assert alice.delete(f"{path}/{mid}").status_code==403
    assert bob.put(f"{path}/{mid}/reaction",json={"emoji":"👍","active":True}).status_code==409


def test_pagination_all_pages_without_duplicates(accounts):
    (alice,bob,_,_),(a,b,_,_)=accounts
    cid=group(alice,[b])
    path=f"/api/chats/{cid}/messages"
    for i in range(8):
        assert send(alice,cid,1,f"page-msg-{i}").status_code==201
    expected=[m["id"] for m in bob.get(path).json()["messages"]]
    result=[]
    cursor=None
    while True:
        page=bob.get(path,params={"limit":3,**({"before":cursor} if cursor else {})}).json()
        result=[m["id"] for m in page["messages"]]+result
        cursor=page["next_before"]
        if cursor is None:
            break
    assert result==expected and len(set(result))==len(result)==9
    for limit in (0,101,-1):
        assert bob.get(path,params={"limit":limit}).status_code==422
