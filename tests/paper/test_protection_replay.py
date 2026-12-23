# SPDX-License-Identifier: AGPL-3.0-or-later
"""Paper replay: protection arms set at entry fire as reduce-only exits (#693).

Each test opens the position through the real paper order service with the
protection on the ticket, then ticks the engine against a moved mark. The exit
must journal through the same order path a manual sell uses and must never be
blocked by an entry gate.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from ezchain_adapters import NoRoute, QuoteRouter
from ezchain_api.models import (
    Base,
    LedgerEntryRow,
    PaperFillRow,
    PaperOrderRow,
    ProtectionArmRow,
    ProtectionEventRow,
)
from ezchain_api.services import paper
from ezchain_api.services.executor import PaperOrderExecutor
from ezchain_core import OrderRequest, TakeProfitTarget
from ezchain_core.protection import exit_retry_wait
from ezchain_engine import protection as engine_protection
from ezchain_engine.protection import evaluate_all_arms

from .conftest import (
    CHAIN,
    TOKEN,
    FakeDexScreener,
    FakeJupiter,
    make_router,
    make_settings,
    make_snapshot,
)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _file_factory(path: Path) -> tuple[object, sessionmaker[Session]]:
    engine = create_engine(f"sqlite+pysqlite:///{path}", future=True)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine, factory = _file_factory(tmp_path / "paper.db")
    yield factory
    engine.dispose()  # type: ignore[attr-defined]


def _entry(
    factory: sessionmaker[Session],
    settings,
    *,
    price: str = "2",
    key: str = "prot-entry",
    **protection: object,
) -> tuple[str, FakeDexScreener, FakeJupiter]:
    dex = FakeDexScreener(make_snapshot(price=Decimal(price), chain=CHAIN, address=TOKEN))
    jupiter = FakeJupiter(price=Decimal(price))
    with factory() as session:
        order = asyncio.run(
            paper.place_order(
                session,
                OrderRequest(
                    chain=CHAIN,
                    token_address=TOKEN,
                    side="buy",
                    amount_usd=Decimal("100"),
                    idempotency_key=key,
                    **protection,  # type: ignore[arg-type]
                ),
                settings,
                dex,
                make_router(dex, jupiter),
            )
        )
        assert order.status == "filled", order.reason
        return order.id, dex, jupiter


def _move(dex: FakeDexScreener, jupiter: FakeJupiter, price: str) -> None:
    dex.set(make_snapshot(price=Decimal(price), chain=CHAIN, address=TOKEN))
    jupiter.price = Decimal(price)


async def _tick(
    factory: sessionmaker[Session], settings, dex: FakeDexScreener, jupiter: FakeJupiter
) -> list:
    executor = PaperOrderExecutor(factory, settings, dex, make_router(dex, jupiter))
    return await evaluate_all_arms(factory, dex, executor, now=NOW)


def _triggers(results: list) -> list:
    return [result for result in results if result.action == "trigger"]


def test_stop_loss_at_entry_fires_as_a_reduce_only_exit(
    session_factory: sessionmaker[Session],
) -> None:
    settings = make_settings()
    entry_id, dex, jupiter = _entry(session_factory, settings, stop_loss_pct=Decimal("8"))
    _move(dex, jupiter, "1.80")

    triggered = _triggers(asyncio.run(_tick(session_factory, settings, dex, jupiter)))

    assert len(triggered) == 1
    with session_factory() as session:
        exit_order = session.get(PaperOrderRow, triggered[0].order_id)
        assert exit_order is not None and exit_order.status == "filled"
        assert exit_order.quote_json is not None
        assert exit_order.quote_json["reduce_only"] is True
        fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == exit_order.id))
        assert fill is not None
        assert fill.side == "sell"
        assert fill.quantity == Decimal("50")
        arm = session.get(ProtectionArmRow, triggered[0].arm_id)
        assert arm is not None and arm.status == "triggered"
        armed_events = list(
            session.scalars(
                select(ProtectionEventRow).where(
                    ProtectionEventRow.arm_id == arm.id,
                    ProtectionEventRow.action == "armed",
                )
            ).all()
        )
        assert [event.order_id for event in armed_events] == [entry_id]


def test_each_take_profit_rung_fires_in_order(
    session_factory: sessionmaker[Session],
) -> None:
    settings = make_settings()
    entry_id, dex, jupiter = _entry(
        session_factory,
        settings,
        take_profit_levels=(
            TakeProfitTarget(gain_pct=Decimal("4")),
            TakeProfitTarget(gain_pct=Decimal("7")),
            TakeProfitTarget(gain_pct=Decimal("10")),
        ),
    )
    with session_factory() as session:
        arm = session.scalars(select(ProtectionArmRow)).one()
        assert arm.order_id == entry_id
        ladder = arm.params["levels"]
        assert [level["gain_pct"] for level in ladder] == ["4", "7", "10"]
        assert sum(Decimal(level["fraction"]) for level in ladder) == Decimal("1")

    seen: list[Decimal] = []
    held = Decimal("50")
    # Each rung clears its threshold by a margin: a partial sell re-books the
    # remaining basis at the cents precision the ledger keeps, so an exact
    # threshold would sit a fraction above the mark on later rungs.
    for price in ("2.09", "2.16", "2.25"):
        _move(dex, jupiter, price)
        triggered = _triggers(asyncio.run(_tick(session_factory, settings, dex, jupiter)))
        assert len(triggered) == 1
        with session_factory() as session:
            exit_order = session.get(PaperOrderRow, triggered[0].order_id)
            assert exit_order is not None and exit_order.status == "filled"
            assert exit_order.quote_json is not None
            assert exit_order.quote_json["reduce_only"] is True
            fill = session.scalar(
                select(PaperFillRow).where(PaperFillRow.order_id == exit_order.id)
            )
            assert fill is not None and fill.side == "sell"
            assert fill.quantity > 0
            seen.append(fill.quantity)
            held -= fill.quantity
            arm = session.get(ProtectionArmRow, triggered[0].arm_id)
            assert arm is not None
            assert arm.triggered_levels == list(range(len(seen)))
        if len(seen) < 3:
            with session_factory() as session:
                assert session.get(ProtectionArmRow, triggered[0].arm_id).status == "armed"
        else:
            with session_factory() as session:
                assert session.get(ProtectionArmRow, triggered[0].arm_id).status == "triggered"

    # The fractions are shares of the entry position: a ladder summing to 1 exits it
    # completely (a rounding residue at the ledger's 18 decimals is not a remainder).
    assert held <= Decimal("0.000000000000000001")


def test_trailing_stop_at_entry_fires_after_a_peak(
    session_factory: sessionmaker[Session],
) -> None:
    settings = make_settings()
    _entry_id, dex, jupiter = _entry(session_factory, settings, trailing_pct=Decimal("1.5"))
    _move(dex, jupiter, "2.10")
    assert _triggers(asyncio.run(_tick(session_factory, settings, dex, jupiter))) == []

    _move(dex, jupiter, "2.06")  # below 2.10 x (1 - 1.5%)
    triggered = _triggers(asyncio.run(_tick(session_factory, settings, dex, jupiter)))

    assert len(triggered) == 1
    with session_factory() as session:
        exit_order = session.get(PaperOrderRow, triggered[0].order_id)
        assert exit_order is not None and exit_order.status == "filled"
        assert exit_order.quote_json is not None
        assert exit_order.quote_json["reduce_only"] is True
        fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == exit_order.id))
        assert fill is not None
        assert fill.side == "sell"
        assert fill.quantity == Decimal("50")


def test_arms_survive_a_restart_and_still_fire(tmp_path: Path) -> None:
    settings = make_settings()
    engine, factory = _file_factory(tmp_path / "restart.db")
    _entry(
        factory,
        settings,
        stop_loss_pct=Decimal("8"),
        take_profit_levels=(
            TakeProfitTarget(gain_pct=Decimal("4")),
            TakeProfitTarget(gain_pct=Decimal("7")),
        ),
        trailing_pct=Decimal("1.5"),
    )
    engine.dispose()  # type: ignore[attr-defined]

    engine, factory = _file_factory(tmp_path / "restart.db")
    try:
        with factory() as session:
            arms = list(session.scalars(select(ProtectionArmRow)).all())
            assert sorted(arm.kind for arm in arms) == ["stop_loss", "take_profit", "trailing_stop"]
            assert all(arm.status == "armed" for arm in arms)
            assert all(arm.order_id is not None for arm in arms)

        dex = FakeDexScreener(make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN))
        jupiter = FakeJupiter(price=Decimal("2"))
        _move(dex, jupiter, "1.80")
        triggered = _triggers(asyncio.run(_tick(factory, settings, dex, jupiter)))
        assert len(triggered) == 1
        with factory() as session:
            exit_order = session.get(PaperOrderRow, triggered[0].order_id)
            assert exit_order is not None and exit_order.status == "filled"
            ledger = session.scalar(
                select(LedgerEntryRow).where(LedgerEntryRow.group_id == exit_order.id).limit(1)
            )
            assert ledger is not None
            fill = session.scalar(
                select(PaperFillRow).where(PaperFillRow.order_id == exit_order.id)
            )
            assert fill is not None and fill.side == "sell"
    finally:
        engine.dispose()  # type: ignore[attr-defined]


def test_a_stop_refused_once_sells_on_a_later_tick(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused try spends its key; the next one must not conflict with it."""
    settings = make_settings()
    _, dex, jupiter = _entry(session_factory, settings, stop_loss_pct=Decimal("8"))
    working = QuoteRouter.quote

    async def no_route(*_: object, **__: object) -> None:
        raise NoRoute("no route")

    monkeypatch.setattr(QuoteRouter, "quote", no_route)
    for price in ("1.80", "1.79", "1.78"):
        _move(dex, jupiter, price)
        held = asyncio.run(_tick(session_factory, settings, dex, jupiter))
        assert [(item.action, item.reason) for item in held] == [("hold", "EXIT_NO_ROUTE")]
    with session_factory() as session:
        refused = list(session.scalars(select(PaperOrderRow).where(PaperOrderRow.side == "sell")))
        # The second try is immediate, the third waits: no row for every tick.
        assert [row.status for row in refused] == ["rejected", "rejected"]
        for row in refused:
            row.created_at -= timedelta(minutes=5)
        session.commit()

    monkeypatch.setattr(QuoteRouter, "quote", working)
    _move(dex, jupiter, "1.77")
    assert len(_triggers(asyncio.run(_tick(session_factory, settings, dex, jupiter)))) == 1
    with session_factory() as session:
        filled = list(session.scalars(select(PaperFillRow).where(PaperFillRow.side == "sell")))
        assert [fill.quantity for fill in filled] == [Decimal("50")]


def test_a_stop_that_filled_before_a_crash_is_recorded_and_never_reused(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings()
    _, dex, jupiter = _entry(session_factory, settings, stop_loss_pct=Decimal("8"))
    _move(dex, jupiter, "1.80")

    def crash(*_: object, **__: object) -> None:
        raise RuntimeError("the process stops between the fill and the arm")

    with monkeypatch.context() as patch:
        patch.setattr(engine_protection, "_book_trigger", crash)
        asyncio.run(_tick(session_factory, settings, dex, jupiter))
    with session_factory() as session:
        assert session.scalars(select(ProtectionArmRow)).one().status == "armed"

    late = _triggers(asyncio.run(_tick(session_factory, settings, dex, jupiter)))
    assert [item.reason for item in late] == ["EXIT_SETTLED_LATE"]
    with session_factory() as session:
        assert session.scalars(select(ProtectionArmRow)).one().status == "triggered"
        assert len(session.scalars(select(PaperFillRow)).all()) == 2


def test_the_wait_between_failed_exits_grows_and_is_bounded() -> None:
    assert [exit_retry_wait(n) for n in (0, 1, 2, 3, 4, 50)] == [0, 0, 15, 30, 60, 900]
    assert exit_retry_wait(50, longest=60) == 60
