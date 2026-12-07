# SPDX-License-Identifier: AGPL-3.0-or-later
"""The product boot pass over the executor's durable outbox (GH-457).

The outbox and the per-claim reconciler are executor code. This pins the composition the
product was missing: a configured outbox is read at startup, a claim the chain proves
dead is closed, a claim it cannot answer stays pending, and a recovered receipt is booked
through the ledger's one write path exactly once.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ezchain_api.config import Settings
from ezchain_api.models import LedgerEntryRow
from ezchain_api.services.chain_rpc import ChainRpc
from ezchain_api.services.executor_reconcile import (
    ChainScopedAttemptLog,
    LedgerJournalSink,
    reconcile_outbox,
    reconcile_outbox_on_boot,
)
from ezchain_core import Fill, journal_from_fill, utcnow
from ezchain_executor import AttemptLog, BroadcastAttempt, FileAttemptLog, RefusedOrder

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


@pytest.fixture
def session_factory(engine: Any) -> sessionmaker[Session]:
    """One factory over the test database: the sink opens and closes its own sessions."""
    return sessionmaker(bind=engine, expire_on_commit=False)


class FakeReader:
    """A chain status capability that answers one chosen outcome."""

    def __init__(self, outcome: str) -> None:
        self.outcome = outcome
        self.hashes: list[str] = []

    async def status(self, tx_hash: str) -> Any:
        self.hashes.append(tx_hash)
        return SimpleNamespace(outcome=self.outcome)


def _attempt(chain: str = CHAIN, *, age_minutes: int = 5) -> BroadcastAttempt:
    return BroadcastAttempt(
        id="order:boot-1",
        group_id="fill:order:boot-1",
        chain=chain,
        token_address=TOKEN,
        side="buy",
        avg_cost_usd=Decimal("0"),
        position_cost_usd=Decimal("0"),
        transaction_digest="digest-1",
        created_at=utcnow() - timedelta(minutes=age_minutes),
        payload_fingerprint="payload-a",
    )


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "data_mode": "fixture",
        "database_url": "sqlite+pysqlite://",
        "auto_create_schema": False,
    }
    values.update(overrides)
    return Settings(**values)


def test_a_recovered_receipt_is_booked_once(session_factory: Any) -> None:
    """The sink is the only writer of recovered legs, and a second pass adds nothing."""
    fill = Fill(
        order_id="order:boot-1",
        side="buy",
        quantity=Decimal("2"),
        price_usd=Decimal("10"),
        notional_usd=Decimal("20"),
        fee_usd=Decimal("0.1"),
    )
    journal = journal_from_fill(fill, chain=CHAIN, token_address=TOKEN)
    sink = LedgerJournalSink(session_factory, book="paper")

    assert not sink.has_group(journal.group_id)
    sink.append(journal)
    assert sink.has_group(journal.group_id)
    with session_factory() as session:
        booked = len(session.scalars(select(LedgerEntryRow.id)).all())

    sink.append(journal)

    with session_factory() as session:
        assert len(session.scalars(select(LedgerEntryRow.id)).all()) == booked


@pytest.mark.asyncio
async def test_a_chain_proven_dead_claim_is_closed_at_boot(
    session_factory: Any, tmp_path: Path
) -> None:
    log = FileAttemptLog(tmp_path / "attempts.jsonl")
    attempt = _attempt()
    log.append(attempt)
    reader = FakeReader("failed")

    rows = await reconcile_outbox(
        attempts=log,
        readers={CHAIN: reader},
        sink=LedgerJournalSink(session_factory, book="paper"),
        mode="paper",
        min_age_seconds=0,
    )

    assert [(row.attempt_id, row.outcome) for row in rows] == [(attempt.id, "failed")]
    assert reader.hashes == ["digest-1"]
    assert log.pending(before=utcnow() + timedelta(seconds=1)) == ()


@pytest.mark.asyncio
async def test_a_confirmed_claim_without_an_executed_amount_stays_pending(
    session_factory: Any, tmp_path: Path
) -> None:
    """A confirmed hash proves inclusion, not a fill: the claim stays open."""
    log = FileAttemptLog(tmp_path / "attempts.jsonl")
    attempt = _attempt()
    log.append(attempt)

    rows = await reconcile_outbox(
        attempts=log,
        readers={CHAIN: FakeReader("confirmed")},
        sink=LedgerJournalSink(session_factory, book="paper"),
        mode="paper",
        min_age_seconds=0,
    )

    assert [(row.attempt_id, row.outcome) for row in rows] == [(attempt.id, "pending")]
    assert [row.id for row in log.pending(before=utcnow() + timedelta(seconds=1))] == [attempt.id]


@pytest.mark.asyncio
async def test_another_chains_claim_is_not_read_by_this_chains_reader(
    session_factory: Any, tmp_path: Path
) -> None:
    log = FileAttemptLog(tmp_path / "attempts.jsonl")
    other = _attempt(chain="base")
    log.append(other)
    reader = FakeReader("failed")

    rows = await reconcile_outbox(
        attempts=ChainScopedAttemptLog(log, CHAIN),
        readers={CHAIN: reader},
        sink=LedgerJournalSink(session_factory, book="paper"),
        mode="paper",
        min_age_seconds=0,
    )

    assert rows == ()
    assert reader.hashes == []
    assert [row.id for row in log.pending(before=utcnow() + timedelta(seconds=1))] == [other.id]


@pytest.mark.asyncio
async def test_an_unconfigured_deployment_runs_no_boot_pass(session_factory: Any) -> None:
    assert await reconcile_outbox_on_boot(_settings(), session_factory, {}) == ()
    assert (
        await reconcile_outbox_on_boot(
            _settings(executor_outbox_path="/nonexistent/attempts.jsonl"), session_factory, {}
        )
        == ()
    )


def test_no_chain_endpoint_means_no_chain_rpc() -> None:
    assert ChainRpc.from_settings(_settings()) is None


def test_the_chain_scoped_view_is_still_an_attempt_log(tmp_path: Path) -> None:
    """The wrapper is handed where an AttemptLog is expected: it keeps that shape."""
    inner = FileAttemptLog(tmp_path / "attempts.jsonl")
    scoped = ChainScopedAttemptLog(inner, CHAIN)
    refusal = RefusedOrder(
        order_id="order:refused-1",
        payload_fingerprint="payload-a",
        reason="SIMULATION_FAILED",
        refused_at=utcnow(),
    )

    assert isinstance(scoped, AttemptLog)

    scoped.refuse(refusal)

    assert scoped.refusals() == (refusal,)
    assert inner.refusals(order_id="order:refused-1") == (refusal,)
