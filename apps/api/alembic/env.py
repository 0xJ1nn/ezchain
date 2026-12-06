# SPDX-License-Identifier: AGPL-3.0-or-later
"""Alembic environment. The URL comes from Settings, never from alembic.ini."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

import ezchain_api.models  # noqa: F401  (register every table on Base.metadata)
from ezchain_api.config import get_settings
from ezchain_api.db import Base

config = context.config

# ``ezchain_api.migrate`` passes an explicit URL; the CLI path reads Settings.
_url = config.attributes.get("database_url") or config.get_main_option("sqlalchemy.url")
if not _url:
    _url = get_settings().database_url
config.set_main_option("sqlalchemy.url", _url.replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
