# SPDX-License-Identifier: AGPL-3.0-or-later
"""The scoped-key migration on the SQLite tail (CONTRACT I8)."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from ezchain_api.db import alembic_config, database_revision, head_revision

COLUMNS = {
    "id",
    "subject",
    "label",
    "token_hash",
    "scopes",
    "write_rate_limit_per_minute",
    "allowed_resources",
    "max_notional_usd",
    "owner",
    "created_at",
    "last_used_at",
    "expires_at",
    "revoked_at",
}


def test_api_keys_upgrades_a_sqlite_database(tmp_path: Path) -> None:
    database = tmp_path / "keys.db"
    url = f"sqlite+pysqlite:///{database}"
    config = alembic_config()
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["database_url"] = url
    engine = create_engine(url)
    # The Postgres-only baseline cannot run on SQLite; seed the table 0007 alters.
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE strategies (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(
            text(
                "CREATE TABLE paper_orders (id VARCHAR(36) PRIMARY KEY, idempotency_key VARCHAR(120))"
            )
        )
    command.stamp(config, "0007_strategy_plugins")
    command.upgrade(config, "head")
    try:
        inspector = inspect(engine)
        assert "api_keys" in inspector.get_table_names()
        columns = {column["name"]: column for column in inspector.get_columns("api_keys")}
        assert set(columns) == COLUMNS
        assert columns["token_hash"]["nullable"] is False
        # A key minted before this column follows the deployment default (NULL).
        assert columns["write_rate_limit_per_minute"]["nullable"] is True
        # A key minted before the resource columns is unrestricted: empty, no ceiling, no owner.
        assert columns["allowed_resources"]["nullable"] is False
        assert columns["max_notional_usd"]["nullable"] is True
        assert columns["owner"]["nullable"] is True
        unique = [
            index["column_names"]
            for index in inspector.get_indexes("api_keys")
            if index.get("unique")
        ]
        assert ["token_hash"] in unique
        with Session(engine) as session:
            assert database_revision(session) == head_revision()
    finally:
        engine.dispose()
