# SPDX-License-Identifier: AGPL-3.0-or-later
"""The device-pairing migration on the SQLite tail (CONTRACT I8)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ezchain_api.db import alembic_config, database_revision, head_revision

CODE_COLUMNS = {
    "id",
    "code_hash",
    "owner",
    "gateway_origin",
    "scope",
    "label",
    "allowed_strategy_ids",
    "allowed_order_ids",
    "created_at",
    "expires_at",
    "redeemed_at",
    "device_id",
}

DEVICE_COLUMNS = {
    "id",
    "owner",
    "label",
    "token_hash",
    "scope",
    "allowed_strategy_ids",
    "allowed_order_ids",
    "created_at",
    "last_seen_at",
    "revoked_at",
}

INSERT_DEVICE = text(
    "INSERT INTO paired_devices "
    "(id, owner, token_hash, scope, allowed_strategy_ids, allowed_order_ids, created_at) "
    "VALUES (:id, 'deployment', :id, :scope, '[]', '[]', CURRENT_TIMESTAMP)"
)


def test_device_pairing_upgrades_a_sqlite_database(tmp_path: Path) -> None:
    database = tmp_path / "devices.db"
    url = f"sqlite+pysqlite:///{database}"
    config = alembic_config()
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["database_url"] = url
    engine = create_engine(url)
    # The Postgres-only baseline cannot run on SQLite; seed the tables 0007 alters.
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE strategies (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(
            text(
                "CREATE TABLE paper_orders "
                "(id VARCHAR(36) PRIMARY KEY, idempotency_key VARCHAR(120))"
            )
        )
    command.stamp(config, "0007_strategy_plugins")
    command.upgrade(config, "head")
    try:
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        assert "device_pairing_codes" in tables
        assert "paired_devices" in tables
        assert {column["name"] for column in inspector.get_columns("device_pairing_codes")} == (
            CODE_COLUMNS
        )
        assert {column["name"] for column in inspector.get_columns("paired_devices")} == (
            DEVICE_COLUMNS
        )
        code_indexes = {
            index["name"]: index for index in inspector.get_indexes("device_pairing_codes")
        }
        device_indexes = {index["name"]: index for index in inspector.get_indexes("paired_devices")}
        assert bool(code_indexes["ix_device_pairing_codes_code_hash"]["unique"])
        assert bool(device_indexes["ix_paired_devices_token_hash"]["unique"])
        with Session(engine) as session:
            assert database_revision(session) == head_revision()

        # The three device scopes are the database's vocabulary, not just a service rule.
        with engine.begin() as connection:
            connection.execute(INSERT_DEVICE, {"id": "device-ok", "scope": "approve"})
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(INSERT_DEVICE, {"id": "device-bad", "scope": "admin"})
    finally:
        engine.dispose()
