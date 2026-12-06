# SPDX-License-Identifier: AGPL-3.0-or-later
"""The book column is added forward-only and existing rows stay in the paper book (GH-461).

The default belongs to the schema, not to a backfill loop: an existing row must never have
to be guessed into a book, and a fresh insert that omits the column must land in paper.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from ezchain_api.db import alembic_config


def _config(url: str) -> Config:
    config = alembic_config()
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["database_url"] = url
    return config


def _postgres_url() -> str:
    url = os.environ.get("EZCHAIN_TEST_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.skip("EZCHAIN_TEST_DATABASE_URL is not a Postgres test database")
    return url


@pytest.fixture
def scratch_postgres() -> Iterator[str]:
    base = _postgres_url()
    parsed = make_url(base)
    name = f"ezchain_ledger_book_{uuid4().hex[:8]}_test"
    admin = parsed.set(drivername="postgresql", database="postgres")
    with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    created = parsed.set(database=name)
    try:
        yield created.render_as_string(hide_password=False)
    finally:
        with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_an_existing_row_becomes_paper_and_the_column_is_not_null(
    scratch_postgres: str,
) -> None:
    config = _config(scratch_postgres)
    command.upgrade(config, "0035_approvals_not_null")
    engine = create_engine(scratch_postgres)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO ledger_entries "
                    "(id, group_id, account, asset, amount, usd_value, kind, created_at) "
                    "VALUES ('legacy', 'genesis', 'cash:USD', 'USD', :amount, :usd, "
                    "'genesis', now())"
                ),
                {"amount": Decimal("10"), "usd": Decimal("10")},
            )
    finally:
        engine.dispose()

    command.upgrade(config, "head")

    engine = create_engine(scratch_postgres)
    try:
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT book FROM ledger_entries WHERE id = 'legacy'")
                ).scalar_one()
                == "paper"
            )
        columns = {
            column["name"]: column for column in inspect(engine).get_columns("ledger_entries")
        }
        assert columns["book"]["nullable"] is False
    finally:
        engine.dispose()
