from fixtures_data import TEST_LOGIN_PASSWORD
import os
import tempfile
from pathlib import Path
test_database_url = os.environ.get("CHAT_TEST_DATABASE_URL")
if test_database_url:
    from sqlalchemy.engine import make_url
    parsed = make_url(test_database_url)
    if parsed.get_backend_name() != "postgresql" or not (parsed.database or "").endswith("_test"):
        raise RuntimeError("CHAT_TEST_DATABASE_URL must point to a dedicated PostgreSQL database ending in _test. Tests delete their application tables.")
os.environ["DATABASE_URL"] = test_database_url or ("sqlite:///" + str(Path(tempfile.mkdtemp()) / "test.db"))
os.environ["COOKIE_SECURE"] = "false"
os.environ["APP_ORIGINS"] = "http://testserver"
os.environ["ALLOW_REGISTRATION"] = "true"
os.environ["VAPID_PRIVATE_KEY"] = ""
os.environ["VAPID_PUBLIC_KEY"] = ""
os.environ["VAPID_SUBJECT"] = ""
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient
from main import app
from database import Base, engine
from routers.user import attempts

@pytest.fixture(autouse=True)
def reset():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    attempts.clear()
    yield
    Base.metadata.drop_all(engine)

@pytest.fixture
def accounts():
    clients = []
    users = []
    for name in ["alice", "bob", "charlie", "david"]:
        c = TestClient(app)
        r = c.post("/api/auth/register", json={"username":name, "display_name":name.title(), "password":TEST_LOGIN_PASSWORD})
        assert r.status_code == 201, r.text
        user = r.json()
        keys = {"account_id":user["id"], "public_key":"-----BEGIN PGP PUBLIC KEY BLOCK-----\n" + "x"*150, "encrypted_private_key":"-----BEGIN PGP PRIVATE KEY BLOCK-----\n"+"x"*150}
        assert c.put("/api/me/keys", json=keys).status_code == 200
        clients.append(c)
        users.append(user["id"])
    return clients, users
