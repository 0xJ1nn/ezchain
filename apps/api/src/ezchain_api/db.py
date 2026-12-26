# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database engine, session factory and Alembic head inspection."""

from __future__ import annotations

import os
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from ezchain_core.models import Base as Base

from .config import get_settings

# Pooled connections per process, and how many requests may hold a session at once. The
# gap is for background work and for the short key check before a request gets its slot.
# While slots stay below connections, no request ever blocks waiting for a connection.
POOL_SIZE = 10
POOL_OVERFLOW = 10
REQUEST_SESSIONS = 12


def _engine_for(url: str) -> Engine:
    """Build the engine with the pragmas an embedded SQLite deployment needs.

    The desktop app runs the API, scheduler and market monitor in one process but FastAPI
    executes synchronous routes in a threadpool. SQLite therefore needs
    ``check_same_thread=False`` plus WAL and a busy timeout; PostgreSQL keeps its normal
    pooled engine.
    """
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return create_engine(
            url,
            pool_pre_ping=True,
            pool_size=POOL_SIZE,
            max_overflow=POOL_OVERFLOW,
            future=True,
        )
    # An in-memory database gives each thread its own connection and takes no overflow.
    in_file = (
        parsed.database not in (None, "", ":memory:") and parsed.query.get("mode") != "memory"
    )
    engine = create_engine(
        url,
        pool_pre_ping=True,
        future=True,
        **({"pool_size": POOL_SIZE, "max_overflow": POOL_OVERFLOW} if in_file else {}),
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection: object, _record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()

    return engine


@lru_cache
def engine() -> Engine:
    return _engine_for(get_settings().database_url)


@lru_cache
def session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=engine(), expire_on_commit=False, future=True)


def get_session() -> Iterator[Session]:
    with session_factory()() as session:
        yield session


def create_schema() -> None:
    """Dev/test shortcut. Production schema changes only through Alembic."""
    if get_settings().environment == "prod":
        raise RuntimeError(
            "create_schema() is disabled in prod; run `ezchain-api migrate` "
            "(or `python -m ezchain_api.migrate`) instead"
        )
    from . import models  # noqa: F401  (register models)

    Base.metadata.create_all(bind=engine())


def alembic_ini_path() -> Path:
    """Locate ``apps/api/alembic.ini`` from the repo root or an installed layout."""
    override = os.environ.get("EZCHAIN_ALEMBIC_INI")
    candidates = [
        Path(override) if override else None,
        Path.cwd() / "alembic.ini",
        Path.cwd() / "apps/api/alembic.ini",
        Path(__file__).resolve().parents[2] / "alembic.ini",
    ]
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            return candidate
    searched = ", ".join(str(item) for item in candidates if item is not None)
    raise RuntimeError(f"alembic.ini not found; set EZCHAIN_ALEMBIC_INI (searched: {searched})")


def alembic_config() -> Config:
    path = alembic_ini_path()
    config = Config(str(path))
    config.set_main_option("script_location", str(path.parent / "alembic"))
    return config


def head_revision() -> str | None:
    """The latest revision in the migration scripts, or None if the directory is empty."""
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def database_revision(session: Session) -> str | None:
    """The applied revision, or None for an unstamped database."""
    try:
        value = session.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
    except Exception:
        try:
            session.rollback()
        except Exception:
            pass
        return None
    return None if value is None else str(value)
