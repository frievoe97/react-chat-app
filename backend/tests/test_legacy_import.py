"""Legacy migration and import are non-destructive, explicit, and repeat-safe."""
from datetime import datetime
import secrets
from pathlib import Path
import bcrypt
import pytest
from sqlalchemy import (MetaData, Table, Column, Integer, String, Boolean, DateTime, Text,
                        select, inspect)
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from database import Base, engine, SessionLocal
from import_legacy import run
from main import app
from models import Account, Chat, Message, Membership


@pytest.fixture
def legacy():
    metadata=MetaData()
    users=Table("users",metadata,Column("id",Integer,primary_key=True),Column("username",String),Column("full_name",String),Column("hashed_password",Text))
    groups=Table("groups",metadata,Column("id",Integer,primary_key=True),Column("name",String))
    memberships=Table("group_memberships",metadata,Column("id",Integer,primary_key=True),Column("group_id",Integer),Column("user_id",Integer),Column("joined_at",DateTime))
    messages=Table("messages",metadata,Column("id",Integer,primary_key=True),Column("sender_id",Integer),Column("receiver_id",Integer),Column("is_group_message",Boolean),Column("content",Text),Column("timestamp",DateTime))
    metadata.create_all(engine)
    password=secrets.token_urlsafe(24)
    digest=bcrypt.hashpw(password.encode(),bcrypt.gensalt(rounds=4)).decode()
    date=lambda day: datetime(2024,1,day)
    with engine.begin() as conn:
        conn.execute(users.insert(),[{"id":10,"username":"OLDALICE","full_name":"Old Alice","hashed_password":digest},{"id":20,"username":"oldbob","full_name":"Old Bob","hashed_password":digest}])
        conn.execute(groups.insert(),[{"id":2,"name":"Old group"},{"id":3,"name":"Orphan group"}])
        conn.execute(memberships.insert(),[
            {"id":1,"group_id":2,"user_id":10,"joined_at":date(1)},
            {"id":2,"group_id":2,"user_id":20,"joined_at":date(3)},
            {"id":3,"group_id":2,"user_id":20,"joined_at":date(4)},
        ])
        conn.execute(messages.insert(),[
            {"id":1,"sender_id":10,"receiver_id":2,"is_group_message":True,"content":"before join","timestamp":date(2)},
            {"id":2,"sender_id":10,"receiver_id":2,"is_group_message":True,"content":"after join","timestamp":date(4)},
            {"id":3,"sender_id":20,"receiver_id":10,"is_group_message":False,"content":"direct text","timestamp":date(4)},
            {"id":4,"sender_id":10,"receiver_id":20,"is_group_message":False,"content":"direct reply","timestamp":date(5)},
            {"id":5,"sender_id":999,"receiver_id":2,"is_group_message":True,"content":"orphan","timestamp":date(5)},
        ])
    try:
        yield metadata,password
    finally:
        metadata.drop_all(engine)


def test_missing_legacy_schema_fails_safely():
    with pytest.raises(RuntimeError,match="Legacy tables not found"):
        run(apply=True)


def test_import_dry_run_real_import_and_repeat_guard(legacy):
    metadata,password=legacy
    with engine.connect() as conn:
        before={t.name:conn.execute(select(t).order_by(t.c.id)).all() for t in metadata.tables.values()}
    run(apply=False)
    with SessionLocal() as db:
        assert db.scalars(select(Account)).all()==[]
        assert db.scalars(select(Chat)).all()==[]
    run(apply=True)
    with SessionLocal() as db:
        assert len(db.scalars(select(Account)).all())==2
        chats=db.scalars(select(Chat)).all()
        assert {c.kind for c in chats}=={"group","direct"}
        assert len(db.scalars(select(Message)).all())==4
        group_id=next(c.id for c in chats if c.kind=="group")
        direct_id=next(c.id for c in chats if c.kind=="direct")
        assert len(db.scalars(select(Membership).where(Membership.chat_id==group_id)).all())==2
        assert all(m.kind=="legacy" for m in db.scalars(select(Message)))
    with TestClient(app) as bob:
        assert bob.post("/api/auth/login",json={"username":"oldbob","password":password}).status_code==200
        assert bob.get("/api/me").json()["public_key"] is None
        assert [m["content"] for m in bob.get(f"/api/chats/{group_id}/messages").json()["messages"]]==["after join"]
        assert bob.get(f"/api/chats/{group_id}").json()["unread"]==0
        assert bob.get(f"/api/chats/{direct_id}").json()["unread"]==0
        assert [m["content"] for m in bob.get(f"/api/chats/{direct_id}/messages").json()["messages"]]==["direct text","direct reply"]
    with pytest.raises(RuntimeError,match="empty new chat tables"):
        run(apply=True)
    with engine.connect() as conn:
        assert {t.name:conn.execute(select(t).order_by(t.c.id)).all() for t in metadata.tables.values()}==before


def test_migration_upgrade_check_downgrade_preserves_legacy_tables(legacy):
    metadata,_=legacy
    Base.metadata.drop_all(engine)
    config=Config(str(Path(__file__).resolve().parents[1]/"alembic.ini"))
    config.set_main_option("script_location",str(Path(__file__).resolve().parents[1]/"alembic"))
    try:
        command.upgrade(config,"head")
        # Alembic check sees unrelated legacy tables as extra removals; migrations
        # deliberately do not touch them. Check presence and data instead here.
        assert set(Base.metadata.tables).issubset(inspect(engine).get_table_names())
        command.downgrade(config,"base")
        assert not set(Base.metadata.tables).intersection(inspect(engine).get_table_names())
        with engine.connect() as conn:
            assert len(conn.execute(select(metadata.tables["users"])).all())==2
            assert len(conn.execute(select(metadata.tables["messages"])).all())==5
    finally:
        # Keep disposable test DB clean for the CI's subsequent migration check.
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
