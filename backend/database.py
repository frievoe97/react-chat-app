import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./chat.db")
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
# Bound lock and statement waits, so a failed concurrent transaction cannot stall
# workers indefinitely. PostgreSQL is the production path.
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {
    "connect_timeout": 5,
    "options": "-c lock_timeout=5000 -c statement_timeout=30000",
}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_timeout=10, connect_args=connect_args)
if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def sqlite_constraints(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

def get_db():
    # Route dependencies use scope="function": release locks/connections before
    # response background tasks emit WebSocket events.
    with SessionLocal() as db:
        yield db
