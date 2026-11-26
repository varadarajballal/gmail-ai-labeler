from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    """Parent class of all database tables."""


def _ensure_sqlite_folder(url):
    # sqlite:///data/labeler.db -> make sure the "data" folder exists
    if url.startswith("sqlite:///") and ":memory:" not in url:
        Path(url.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)


_ensure_sqlite_folder(settings.database_url)
engine = create_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db():
    """Create the tables if they do not exist yet (safe to call on every start)."""
    from . import models  # noqa: F401  (importing registers the tables on Base)

    Base.metadata.create_all(engine)
