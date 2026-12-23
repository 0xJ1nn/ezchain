# SPDX-License-Identifier: AGPL-3.0-or-later
"""The boot/periodic chain verifier runs the existing pass in a deployment (GH-460).

``onchain.verify_book`` already detects drift and quarantines it; these tests pin the
caller that was missing: every book is checked, a pass that fails does not end the watch,
and the loop stops when asked.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from ezchain_api.config import Settings
from ezchain_api.models import Base, LedgerEntryRow, TrackedAccountRow
from ezchain_api.services import onchain, onchain_reconcile, paper
from ezchain_core.ledger import buy_entries

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


class FakeChain:
    """A chain capability that answers the balance the test chose."""

    def __init__(self, balances: dict[tuple[str, str, str], Decimal]) -> None:
        self.balances = balances
        self.on_read: Any = None

    async def token_balance(
        self, *, chain: str, address: str, token_address: str
    ) -> Decimal | None:
        if self.on_read is not None:
            self.on_read()
        return self.balances.get((chain, address, token_address))


@pytest.fixture
def session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def _seed(factory: sessionmaker[Session], quantity: str = "2") -> None:
    with factory() as session:
        paper.ensure_genesis(session, Decimal("100"))
        for entry in buy_entries(
            chain=CHAIN,
            token_address=TOKEN,
            quantity=Decimal(quantity),
            price_usd=Decimal("10"),
            fee_bps=0,
        ):
            session.add(LedgerEntryRow(**replace(entry, book="live").to_row("live-buy")))
        session.add(
            TrackedAccountRow(book="live", chain=CHAIN, address="chain-address", label="bench")
        )
        session.commit()


@pytest.mark.asyncio
async def test_a_drift_is_detected_by_the_periodic_pass(
    session_factory: sessionmaker[Session],
) -> None:
    _seed(session_factory)
    verifier = onchain_reconcile.ChainVerifier(
        session_factory=session_factory,
        readers={CHAIN: FakeChain({(CHAIN, "chain-address", TOKEN): Decimal("1")})},
        recheck_seconds=0.01,
    )

    results = await verifier.run_once()

    assert [result.book for result in results] == ["paper", "live"]
    live = next(result for result in results if result.book == "live")
    assert live.checked == 1
    assert [drift.reason for drift in live.drifts] == ["RECONCILE_DRIFT"]
    with session_factory() as session:
        assert onchain.active_quarantine(session, book="live", chain=CHAIN) is not None


@pytest.mark.asyncio
async def test_the_loop_runs_one_pass_then_stops(
    session_factory: sessionmaker[Session],
) -> None:
    _seed(session_factory)
    reader = FakeChain({(CHAIN, "chain-address", TOKEN): Decimal("2")})
    verifier = onchain_reconcile.ChainVerifier(
        session_factory=session_factory, readers={CHAIN: reader}, interval_seconds=60
    )
    reader.on_read = verifier.stop

    await asyncio.wait_for(verifier.run_forever(), timeout=5)


@pytest.mark.asyncio
async def test_a_failed_pass_does_not_end_the_watch(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    verifier = onchain_reconcile.ChainVerifier(
        session_factory=session_factory,
        readers={CHAIN: FakeChain({})},
        interval_seconds=0.01,
    )
    passes: list[int] = []

    async def flaky() -> tuple[()]:
        passes.append(len(passes))
        if len(passes) == 1:
            raise RuntimeError("the database went away")
        verifier.stop()
        return ()

    monkeypatch.setattr(verifier, "run_once", flaky)

    await asyncio.wait_for(verifier.run_forever(), timeout=5)

    assert len(passes) == 2


def test_no_chain_reader_makes_no_verifier(settings: Settings) -> None:
    assert onchain_reconcile.build_chain_verifier(settings, lambda: None, {}) is None  # type: ignore[arg-type]
