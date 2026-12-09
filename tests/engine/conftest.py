# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared fixtures for the strategy engine tests.

SQLite keeps the tests fast and deterministic. The production schema is Postgres; the
models use a JSON variant so the same metadata works on both.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ezchain_api.models  # noqa: F401  (register tables on Base.metadata)
from ezchain_api.db import Base
from ezchain_api.models import StrategyArmingRow, StrategyRow
from ezchain_core.strategy import approval_identity


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        # SQLite ignores foreign keys unless asked; Postgres enforces them.
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    yield factory
    engine.dispose()


@pytest.fixture
def add_strategy(session_factory: sessionmaker[Session]) -> Callable[..., str]:
    def _add(
        *,
        kind: str = "momentum",
        params: dict[str, Any] | None = None,
        status: str = "active",
        last_run_at: datetime | None = None,
        chain: str = "solana",
        token_address: str = "So11111111111111111111111111111111111111112",
        token_symbol: str = "TEST",
        risk_profile: str | None = None,
        armed: bool | None = None,
    ) -> str:
        """A strategy row; an active one is armed unless ``armed=False``.

        The arming gate refuses an order from an active strategy with no arming row, so
        the default keeps the pre-arming scheduler tests exercising their own gate. A test
        about the gate passes ``armed=False`` or writes its own limits.
        """
        with session_factory() as session:
            row = StrategyRow(
                name=f"test {kind}",
                chain=chain,
                token_address=token_address,
                token_symbol=token_symbol,
                kind=kind,
                params=params or {},
                status=status,
                last_run_at=last_run_at,
                risk_profile=risk_profile,
            )
            session.add(row)
            session.flush()
            if armed is None:
                armed = status == "active"
            if armed:
                graph_hash, template_version = approval_identity(
                    row.kind, row.params or {}, row.plugin_version
                )
                session.add(
                    StrategyArmingRow(
                        strategy_id=row.id,
                        notional_cap_usd=Decimal("1000000"),
                        max_positions=100,
                        daily_loss_limit_usd=Decimal("1000000"),
                        approval_mode="auto",
                        backtest_id="test-backtest",
                        paper_forward_started_at=datetime(2026, 1, 1, tzinfo=UTC),
                        paper_forward_ended_at=datetime(2026, 1, 2, tzinfo=UTC),
                        graph_hash=graph_hash,
                        template_version=template_version,
                        approved_by_kind="human",
                        approved_by_id="test",
                        approved_at=datetime.now(UTC),
                    )
                )
            session.commit()
            session.refresh(row)
            return row.id

    return _add
