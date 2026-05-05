"""SQLAlchemy engine + session factory."""
import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from .models import Base

_DEFAULT_DB_PATH = Path(__file__).parent.parent / "data" / "grants.db"


def get_db_path() -> Path:
    env = os.environ.get("GRANTS_DB_PATH")
    return Path(env) if env else _DEFAULT_DB_PATH


def get_engine(db_path: Path | None = None):
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}", echo=False)

    # Enable WAL mode for better concurrent reads
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_conn, _):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def init_db(engine=None):
    """Create all tables."""
    eng = engine or get_engine()
    Base.metadata.create_all(eng)
    return eng


def get_session(engine=None):
    """Return a new Session class bound to the given (or default) engine."""
    eng = engine or get_engine()
    return sessionmaker(bind=eng)
