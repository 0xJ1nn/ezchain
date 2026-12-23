# SPDX-License-Identifier: AGPL-3.0-or-later
"""The persisted rows the engine and the API both read.

The API owns the write path, and the engine reads the ledger, a strategy and its
arming. Those three rows therefore live in the one layer both may import
(``ezchain_core``), so the engine never imports the API (ADR-0050, ADR-0052,
ADR-0053) while one mapped class still describes one table. This module is not
imported by :mod:`ezchain_core` itself: a consumer that wants only the pure domain
primitives never loads SQLAlchemy through it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    TypeDecorator,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeEngine


class Base(DeclarativeBase):
    pass


class _ExactDecimal(TypeDecorator[Decimal]):
    """Exact decimal storage: NUMERIC on Postgres, TEXT on SQLite.

    SQLite has no native decimal type and would round-trip money through binary floats.
    Paper tests run on SQLite, so storing the decimal string keeps every fill and ledger
    entry exact and makes reconciliation assertions meaningful.
    """

    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int, scale: int) -> None:
        super().__init__()
        self.precision = precision
        self.scale = scale

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "sqlite":
            return dialect.type_descriptor(Text())
        return dialect.type_descriptor(Numeric(self.precision, self.scale))

    def process_bind_param(self, value: object, dialect: Dialect) -> object:
        if value is None:
            return None
        if dialect.name == "sqlite":
            return str(value)
        return Decimal(str(value))

    def process_result_value(self, value: object, dialect: Dialect) -> Decimal | None:
        if value is None:
            return None
        return Decimal(str(value))


MONEY = _ExactDecimal(38, 8)
# Unit prices of long-tail tokens reach 1e-10 USD; eight decimals would round a mark (and
# every position value derived from it) by tens of percent. Prices keep eighteen.
PRICE = _ExactDecimal(38, 18)
QUANTITY = _ExactDecimal(38, 18)
JSONType = JSON().with_variant(JSONB(), "postgresql")


def new_id() -> str:
    return str(uuid4())


def now() -> datetime:
    return datetime.now(UTC)


class LedgerEntryRow(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        # A genesis journal has exactly one cash and one equity leg per book. Two
        # processes racing on first boot must not both write a second genesis; the partial
        # unique index makes the loser fail its transaction instead of doubling the
        # starting cash. The book is part of the key: the live book has its own genesis
        # journal on the same account names.
        Index(
            "uq_ledger_genesis_account",
            "book",
            "group_id",
            "account",
            unique=True,
            postgresql_where=text("group_id = 'genesis'"),
            sqlite_where=text("group_id = 'genesis'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True, index=True)
    # A live fill's group is ``fill:order:`` and the order's idempotency key.
    group_id: Mapped[str] = mapped_column(String(200), index=True)
    account: Mapped[str] = mapped_column(String(160), index=True)
    asset: Mapped[str] = mapped_column(String(160))
    amount: Mapped[Decimal] = mapped_column(QUANTITY)
    usd_value: Mapped[Decimal] = mapped_column(MONEY)
    kind: Mapped[str] = mapped_column(String(32))
    # The book this leg belongs to: ``paper`` or ``live``. One accountant, two partitions:
    # a read model filters on this and never sums the other book. Existing rows are the
    # paper book, so the column is NOT NULL with a ``paper`` server default.
    book: Mapped[str] = mapped_column(
        String(8), default="paper", server_default="paper", index=True
    )
    # The paper wallet this cash leg settles to. Null means the row predates wallets or
    # belongs to the genesis journal, which settles to the paper settlement wallet. The
    # ledger account is unchanged; this only attributes an existing cash row to a wallet.
    wallet_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    # The actor that placed the order this journal group belongs to, copied onto every
    # leg so the journal itself says who. The genesis journal and any rows written before
    # the columns existed carry no kind; they read as unknown.
    actor_kind: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # The agent bucket this cash leg was drawn from or returned to. Null on a leg that
    # does not move cash out of the account, a person's order, and every row written
    # before buckets existed. The bucket's deployment is replayed from these rows; there
    # is no stored bucket balance.
    bucket_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class StrategyRow(Base):
    __tablename__ = "strategies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120))
    chain: Mapped[str] = mapped_column(String(40), index=True)
    token_address: Mapped[str] = mapped_column(String(160), index=True)
    token_symbol: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(24))
    params: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    # Pinned plugin identity. Null for the five built-in declarative kinds. The version
    # is the installed manifest version at creation time, not a floating lookup.
    plugin_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    plugin_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    # The trade profile this strategy's orders carry. Null inherits the deployment default,
    # so a strategy written before this column keeps exactly its current behaviour. The
    # profile is a per-strategy override of the same policy the order gate applies; it is
    # never a second resolver.
    risk_profile: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # The principal that created the strategy, on the server. An order the engine places
    # for this strategy is attributed to the strategy, but its automation tier belongs to
    # the principal that wrote it: a strategy an agent created is an agent's automation.
    # Null means the provenance predates these columns; the order gate treats unknown
    # provenance as automation rather than letting it run unattended.
    created_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_by_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StrategyArmingRow(Base):
    """The person's approval that lets a strategy schedule orders, with its limits.

    One row per strategy. It names the exact strategy approved (the parameter hash and
    the template version), the backtest and the completed paper-forward window behind the
    decision, and the four limits the scheduler enforces before an order. A strategy with
    no row is not armed: its orders are refused, not guessed.
    """

    __tablename__ = "strategy_armings"

    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"), primary_key=True)
    notional_cap_usd: Mapped[Decimal] = mapped_column(MONEY)
    max_positions: Mapped[int] = mapped_column(Integer)
    daily_loss_limit_usd: Mapped[Decimal] = mapped_column(MONEY)
    # ``auto`` lets a scheduled run order inside the limits. ``confirm`` is refused at
    # arming: a run cannot raise an order-approval row yet, so a confirm hold would never
    # reach a person. A stored row with anything but auto is refused by the gate.
    approval_mode: Mapped[str] = mapped_column(String(16))
    backtest_id: Mapped[str] = mapped_column(String(36))
    paper_forward_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    paper_forward_ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    graph_hash: Mapped[str] = mapped_column(String(64))
    template_version: Mapped[str] = mapped_column(String(64))
    approved_by_kind: Mapped[str] = mapped_column(String(16))
    approved_by_id: Mapped[str] = mapped_column(String(120))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


__all__ = [
    "JSONType",
    "MONEY",
    "PRICE",
    "QUANTITY",
    "Base",
    "LedgerEntryRow",
    "StrategyArmingRow",
    "StrategyRow",
    "new_id",
    "now",
]
