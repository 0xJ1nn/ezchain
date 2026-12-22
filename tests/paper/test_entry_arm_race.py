# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nobody arms an exit while a fill that may arm the same kind is being written.

The fill looks for armed exits of the kinds its ticket asks for, then writes its own in the
same transaction. An exit armed in between would make the one-armed-exit-per-kind index
refuse the whole fill, so every writer of an armed exit takes the lock the fill holds.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from ezchain_api.db import Base
from ezchain_api.models import PaperFillRow, ProtectionArmRow
from ezchain_api.services import account_lock, paper, protection

from .conftest import CHAIN, TOKEN, make_request, make_router


def _arm(session: Session) -> None:
    protection.create_arm(
        session,
        chain=CHAIN,
        token_address=TOKEN,
        token_symbol="TEST",
        kind="stop_loss",
        params={"price_usd": "90"},
    )


def _arm_set(session: Session) -> None:
    protection.create_arm_set(
        session,
        chain=CHAIN,
        token_address=TOKEN,
        token_symbol="TEST",
        source="trade_screen",
        expected_armed=[],
        arms=[{"kind": "stop_loss", "params": {"price_usd": "90"}}],
    )


@pytest.mark.parametrize("write", [_arm, _arm_set], ids=["single", "set"])
def test_arming_takes_the_account_lock_before_it_reads(
    session: Session, monkeypatch: pytest.MonkeyPatch, write: Callable[[Session], None]
) -> None:
    order: list[str] = []
    monkeypatch.setattr(protection, "lock_paper_account", lambda _s: order.append("lock"))

    def held(*_args: Any) -> Decimal:
        order.append("read")
        return Decimal(1)

    monkeypatch.setattr(protection, "_position_quantity", held)
    write(session)
    assert order[:2] == ["lock", "read"]


def test_a_fill_and_an_arm_take_the_same_postgres_lock() -> None:
    statements: list[tuple[str, dict[str, str]]] = []
    fake: Any = SimpleNamespace(
        get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
        execute=lambda statement, params: statements.append((str(statement), params)),
    )
    with paper._serialized_paper_fill(fake):
        pass
    account_lock.lock_paper_account(fake)
    assert len(statements) == 2
    assert statements[0] == statements[1]
    assert "pg_advisory_xact_lock" in statements[0][0]


def test_on_sqlite_nobody_can_write_between_the_check_and_the_commit(
    tmp_path: Path,
    settings: Any,
    dex: Any,
    jupiter: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fill already holds SQLite's write lock when it looks for armed exits."""
    database = tmp_path / "race.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{database}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    real = protection.create_arm
    refused: list[str] = []

    def create_arm(session: Session, **kwargs: Any) -> ProtectionArmRow:
        rival = sqlite3.connect(database, timeout=0)
        try:
            rival.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            refused.append(str(exc))
        finally:
            rival.close()
        return real(session, **kwargs)

    monkeypatch.setattr(protection, "create_arm", create_arm)
    request = replace(
        make_request(amount_usd="50"), stop_loss_pct=Decimal("8"), take_profit_pct=Decimal("20")
    )
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        order = asyncio.run(
            paper.place_order(session, request, settings, dex, make_router(dex, jupiter))
        )
        assert order.status == "filled"
        assert len(list(session.scalars(select(PaperFillRow)))) == 1
        kinds = sorted(session.scalars(select(ProtectionArmRow.kind)))
    engine.dispose()
    assert kinds == ["stop_loss", "take_profit"]
    assert refused == ["database is locked", "database is locked"]
