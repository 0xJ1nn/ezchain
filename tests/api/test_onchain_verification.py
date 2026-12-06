# SPDX-License-Identifier: AGPL-3.0-or-later
"""On-chain verification detects drift, quarantines, and never rewrites the ledger (GH-460).

The chain is fabricated here: a reader that answers a chosen balance. The assertions are
about the ledger's reaction — the drift is reported with its typed reason, the account is
quarantined, the journal rows are byte-for-byte what they were, and a new entry on that
chain is refused until an operator clears the quarantine.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from tests.paper.conftest import (
    CHAIN,
    TOKEN,
    FakeDexScreener,
    FakeJupiter,
    make_request,
    make_settings,
    make_snapshot,
    place,
)

from ezchain_api.models import (
    Base,
    LedgerEntryRow,
    LedgerQuarantineRow,
    PaperFillRow,
    PaperOrderRow,
    TrackedAccountRow,
)
from ezchain_api.services import account_read, onchain, paper
from ezchain_core.ledger import buy_entries


class FakeChain:
    """A chain capability that answers the balance the test chose."""

    def __init__(self, balances: dict[tuple[str, str, str], Decimal]) -> None:
        self.balances = balances

    async def token_balance(
        self, *, chain: str, address: str, token_address: str
    ) -> Decimal | None:
        return self.balances.get((chain, address, token_address))


@pytest.fixture
def session() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        yield db
    engine.dispose()


def _live_buy(session: Session, quantity: Decimal, price: Decimal) -> None:
    """Write a live-book position directly: the live writer does not exist yet."""
    for entry in buy_entries(
        chain=CHAIN,
        token_address=TOKEN,
        quantity=quantity,
        price_usd=price,
        fee_bps=0,
    ):
        row = replace(entry, book="live").to_row("live-buy")
        session.add(LedgerEntryRow(**row))
    session.commit()


def _ledger_snapshot(session: Session) -> list[tuple]:
    return [
        (row.id, row.seq, row.account, Decimal(str(row.usd_value)), row.created_at)
        for row in session.scalars(select(LedgerEntryRow).order_by(LedgerEntryRow.seq))
    ]


@pytest.mark.asyncio
async def test_a_fabricated_drift_is_reported_quarantined_and_never_rewritten(
    session: Session,
) -> None:
    paper.ensure_genesis(session, Decimal("100"))
    _live_buy(session, Decimal("2"), Decimal("10"))
    session.add(TrackedAccountRow(book="live", chain=CHAIN, address="chain-address", label="bench"))
    session.commit()
    before = _ledger_snapshot(session)
    reader = FakeChain({(CHAIN, "chain-address", TOKEN): Decimal("1.5")})

    result = await onchain.verify_book(session, readers={CHAIN: reader}, book="live")

    assert result.checked == 1
    assert [item.reason for item in result.drifts] == ["RECONCILE_DRIFT"]
    assert result.drifts[0].expected == "2"
    assert result.drifts[0].observed == "1.5"
    quarantined = onchain.active_quarantine(session, book="live", chain=CHAIN)
    assert quarantined is not None
    assert quarantined.reason == "RECONCILE_DRIFT"
    assert quarantined.account.endswith(TOKEN)
    # Evidence, not a correction: the tape is unchanged.
    assert _ledger_snapshot(session) == before
    feed = account_read.alerts(session, make_settings())
    assert "RECONCILE_DRIFT" in {item["code"] for item in feed["alerts"]}


@pytest.mark.asyncio
async def test_an_unreadable_balance_is_unverified_and_not_quarantined(
    session: Session,
) -> None:
    paper.ensure_genesis(session, Decimal("100"))
    _live_buy(session, Decimal("2"), Decimal("10"))
    session.add(TrackedAccountRow(book="live", chain=CHAIN, address="chain-address"))
    session.commit()

    result = await onchain.verify_book(session, readers={}, book="live")

    assert [item.reason for item in result.unverified] == ["RECONCILE_UNVERIFIED"]
    assert result.drifts == ()
    assert onchain.active_quarantine(session, book="live", chain=CHAIN) is None


def test_a_quarantine_blocks_new_risk_until_an_operator_clears_it(
    session: Session,
) -> None:
    settings = make_settings()
    dex = FakeDexScreener(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    jupiter = FakeJupiter()
    place(session, settings, dex, jupiter, make_request(amount_usd="100", key="before-drift"))

    session.add(
        TrackedAccountRow(book="paper", chain=CHAIN, address="paper-address", label="tracked")
    )
    session.commit()
    reader = FakeChain({(CHAIN, "paper-address", TOKEN): Decimal("0.04")})
    result = asyncio.run(onchain.verify_book(session, readers={CHAIN: reader}, book="paper"))
    assert result.drifts, "the fabricated chain balance must be a drift"

    blocked = place(
        session, settings, dex, jupiter, make_request(amount_usd="100", key="after-drift")
    )
    assert blocked.status == "rejected"
    assert blocked.reason == "RECONCILE_DRIFT"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1

    quarantine = onchain.active_quarantine(session, book="paper", chain=CHAIN)
    assert quarantine is not None
    onchain.clear_quarantine(
        session,
        quarantine.id,
        actor_kind="human",
        actor_id="human:operator",
        note="bridge migration finished",
    )

    filled = place(
        session, settings, dex, jupiter, make_request(amount_usd="100", key="after-clear")
    )
    assert filled.status == "filled"
    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) >= 1


def test_clearing_is_typed_and_idempotent_enough_to_be_safe(session: Session) -> None:
    session.add(
        LedgerQuarantineRow(
            book="paper",
            chain=CHAIN,
            account="position:x",
            reason="RECONCILE_DRIFT",
            detail={},
            opened_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    session.commit()
    row = onchain.active_quarantines(session)[0]
    onchain.clear_quarantine(
        session, row.id, actor_kind="human", actor_id="human:operator", note="checked"
    )
    with pytest.raises(onchain.QuarantineError):
        onchain.clear_quarantine(session, row.id, actor_kind="human", actor_id="human:operator")
