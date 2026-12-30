"""HTTP session lifecycle, input validation, and privacy boundaries."""
from fixtures_data import TEST_LOGIN_PASSWORD
from datetime import timedelta
import secrets

import bcrypt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

import auth
from database import SessionLocal
from main import app
from models import Account, Session, now
from test_groups import group

@pytest.fixture
def registration():
    return {"username": "New.User", "display_name": " New User ", "password": secrets.token_urlsafe(24)}

@pytest.mark.parametrize("changes", [
    {"username": "ab"}, {"username": "has space"}, {"username": "a"*33},
    {"display_name": " "}, {"display_name": "a"*101}, {"password": "short"},
    {"password": "a"*129}, {"is_admin": True},
])
def test_registration_rejects_invalid_input(registration, changes):
    with TestClient(app) as client:
        assert client.post("/api/auth/register", json={**registration, **changes}).status_code == 422
        with SessionLocal() as db:
            assert db.scalars(select(Account)).all() == []


def test_registration_normalizes_and_rejects_duplicates(registration):
    with TestClient(app) as client:
        response = client.post("/api/auth/register", json=registration)
        assert response.status_code == 201
        assert response.json()["username"] == "new.user"
        assert response.json()["display_name"] == "New User"
        assert "password_hash" not in response.json()
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
        assert client.post("/api/auth/register", json={**registration, "username": "NEW.USER"}).status_code == 409
        with SessionLocal() as db:
            saved = db.scalar(select(Account))
            session = db.scalar(select(Session))
            assert saved.password_hash != registration["password"]
            assert auth.password_valid(registration["password"], saved.password_hash)
            assert session.token_hash == auth.digest(client.cookies[auth.COOKIE])


def test_signups_can_be_disabled(monkeypatch, registration):
    monkeypatch.setenv("ALLOW_REGISTRATION", "false")
    assert TestClient(app).post("/api/auth/register", json=registration).status_code == 403


def test_session_rotation_expiry_and_logout(registration):
    with TestClient(app) as client, TestClient(app) as replay:
        assert client.post("/api/auth/register", json=registration).status_code == 201
        old_cookie = client.cookies[auth.COOKIE]
        credentials = {k: registration[k] for k in ("username", "password")}
        for username in ("missing-user", registration["username"]):
            result = replay.post("/api/auth/login", json={"username": username, "password": secrets.token_urlsafe(20)})
            assert result.status_code == 401
            assert result.json()["detail"] == "Incorrect username or password."
        assert client.post("/api/auth/login", json=credentials).status_code == 200
        fresh = client.cookies[auth.COOKIE]
        assert fresh != old_cookie
        replay.cookies.set(auth.COOKIE, old_cookie)
        assert replay.get("/api/me").status_code == 401
        with SessionLocal() as db:
            db.get(Session, auth.digest(fresh)).expires_at = now() - timedelta(seconds=1)
            db.commit()
        assert client.get("/api/me").status_code == 401
        assert client.post("/api/auth/login", json=credentials).status_code == 200
        replay.cookies.set(auth.COOKIE, client.cookies[auth.COOKIE])
        assert replay.get("/api/me").status_code == 200
        assert client.post("/api/auth/logout").status_code == 200
        assert replay.get("/api/me").status_code == 401
        assert client.post("/api/auth/logout").status_code == 200


def test_secure_cookie_policy(monkeypatch, registration):
    monkeypatch.setattr(auth, "SECURE_COOKIE", True)
    with TestClient(app, base_url="https://testserver") as client:
        response = client.post("/api/auth/register", json=registration)
        assert response.status_code == 201
        assert "secure" in response.headers["set-cookie"].lower()
        assert client.get("/api/me").status_code == 200


def test_legacy_bcrypt_rehashed_on_login(registration):
    password = registration["password"]
    with SessionLocal() as db:
        db.add(Account(username="legacy", display_name="Legacy", password_hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()))
        db.commit()
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"username": "legacy", "password": password}).status_code == 200
        with SessionLocal() as db:
            assert db.scalar(select(Account)).password_hash.startswith("$argon2")
    assert not auth.password_valid(password, "invalid hash")


def test_throttle_recovers_after_window(monkeypatch):
    from routers import user
    clock = [1000.0]
    # Replace the module's time object, not the global monotonic clock used by asyncio.
    from types import SimpleNamespace
    monkeypatch.setattr(user, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    with TestClient(app) as client:
        for i in range(10):
            # Valid shape, closed registration, so the limiter is exercised without hashing.
            monkeypatch.setenv("ALLOW_REGISTRATION", "false")
            assert client.post("/api/auth/register", json={"username": "test", "display_name": "Test", "password": secrets.token_urlsafe(20)}).status_code == 403
        assert client.post("/api/auth/register", json={"username": "test", "display_name": "Test", "password": secrets.token_urlsafe(20)}).status_code == 429
        clock[0] += 61
        assert client.post("/api/auth/register", json={"username": "test", "display_name": "Test", "password": secrets.token_urlsafe(20)}).status_code == 403


@pytest.mark.parametrize("headers,status", [
    ({"origin":"https://untrusted.invalid"}, 403),
    ({"sec-fetch-site":"cross-site"}, 403),
    ({"content-length":"invalid"}, 400),
    ({"content-length":str(15*1024*1024)}, 413),
])
def test_request_guard(headers, status):
    assert TestClient(app).post("/api/auth/logout", headers=headers).status_code == status


def test_non_public_account_fields_never_exposed(accounts):
    (alice,bob,_,_), (a,b,_,_) = accounts
    cid = group(alice, [b])
    assert alice.patch("/api/me", json={"display_name":" Alice Renamed ", "show_presence":False}).json()["display_name"] == "Alice Renamed"
    for entry in [*bob.get("/api/users?q=ALICE").json(), *bob.get(f"/api/chats/{cid}").json()["members"]]:
        assert "encrypted_private_key" not in entry and "password_hash" not in entry
        if entry["id"] == a:
            assert "online" not in entry and "last_seen" not in entry
    assert alice.get("/api/users?q=alice").json() == []
    assert alice.get("/api/users?q=%25%25").json() == []
    assert alice.get("/api/users?q=+%20").json() == []
    assert alice.get("/api/users?q=a").status_code == 422
    assert alice.patch("/api/me", json={"display_name":" ", "show_presence":True}).status_code == 422


def test_key_setup_validation_and_immutability(registration):
    client = TestClient(app)
    assert client.post("/api/auth/register", json=registration).status_code == 201
    account = client.get("/api/me").json()
    assert account["public_key"] is None
    assert client.put("/api/me/keys", json={"account_id":account["id"], "public_key":"x"*150, "encrypted_private_key":"x"*150}).status_code == 422
    # The backend validates envelope shape; cryptographic key parsing is tested in the frontend.
    keys = {"account_id":account["id"], "public_key":"-----BEGIN PGP PUBLIC KEY BLOCK-----\n"+"x"*150,
            "encrypted_private_key":"-----BEGIN PGP PRIVATE KEY BLOCK-----\n"+"y"*150}
    assert client.put("/api/me/keys", json={**keys,"account_id":account["id"]+1}).status_code == 409
    assert client.get("/api/me").json()["public_key"] is None
    assert client.put("/api/me/keys", json=keys).status_code == 200
    assert client.put("/api/me/keys", json={**keys,"public_key":keys["public_key"]+"changed"}).status_code == 409
    assert client.get("/api/me").json()["public_key"] == keys["public_key"]


def test_database_unavailable_returns_sanitized_error(monkeypatch):
    import database
    # health imports SessionLocal inside its handler.
    def unavailable():
        raise OperationalError("private query", {}, RuntimeError("private db details"))
    monkeypatch.setattr(database, "SessionLocal", unavailable)
    response = TestClient(app).get("/api/health")
    assert response.status_code == 503
    assert response.headers["retry-after"] == "1"
    assert "private" not in response.text


def test_health_and_cache_policy():
    response = TestClient(app).get("/api/health")
    assert response.json() == {"status":"ok"}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_account_deletion_revokes_all_sessions_and_removes_push(accounts):
    from models import PushSubscription
    from test_realtime_push import subscription
    (alice,bob,_,_),(a,b,_,_)=accounts
    with TestClient(app) as other:
        assert other.post("/api/auth/login",json={"username":"bob","password":TEST_LOGIN_PASSWORD}).status_code==200
        assert bob.post("/api/push/subscribe",json=subscription("deleted")).status_code==200
        cid=group(alice,[b])
        assert bob.request("DELETE","/api/me",json={"password":"wrong"}).status_code==403
        assert bob.get(f"/api/chats/{cid}").status_code==200
        assert bob.request("DELETE","/api/me",json={"password":TEST_LOGIN_PASSWORD}).status_code==200
        assert other.get("/api/me").status_code==401
        assert other.post("/api/auth/login",json={"username":"bob","password":TEST_LOGIN_PASSWORD}).status_code==401
        assert alice.get("/api/users?q=bob").json()==[]
        with SessionLocal() as db:
            user=db.get(Account,b)
            assert user.deleted_at and user.encrypted_private_key is None
            assert db.scalars(select(Session).where(Session.user_id==b)).all()==[]
            assert db.scalars(select(PushSubscription).where(PushSubscription.user_id==b)).all()==[]
