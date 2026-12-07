# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQLAlchemy models for the paper slice."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Delete,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    Update,
    event,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, ORMExecuteState, Session, mapped_column
from sqlalchemy.types import TypeEngine

from .db import Base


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
    group_id: Mapped[str] = mapped_column(String(36), index=True)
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


class LedgerSealRow(Base):
    """The recorded tamper-evidence head of the persisted ledger tape.

    One row: the journal's walk is a single ordered chain, not a per-group one. The write
    path recomputes the chain over ``ledger_entries`` and compares it with this row before
    it commits a new journal, and the reconciliation read does the same. A row that was
    edited behind the ledger's back changes the chain, so the next journal refuses.

    The row is evidence, never an account: no balance is derived from it. It is written in
    the same transaction as the journal it seals, so the head and the tape it describes
    cannot disagree after a crash (CONTRACT I1).
    """

    __tablename__ = "ledger_seal"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    head: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class AgentBucketRow(Base):
    """One agent's spending cap. The row is the setting; the ledger is the account.

    ``agent_id`` is the agent key id, which is how an agent order is addressed
    (``OrderActor.id`` for a scoped key). ``owner`` is the user who set the cap, recorded
    so an operator can see whose cash was set aside. ``cap_usd`` is the most net cash the
    agent may deploy; an agent with no row has no bucket limit beyond the account's own
    gates, which is the unchanged behaviour.

    Nothing here is a balance. What the agent has deployed is the sum of the ``cash:USD``
    ledger legs attributed to ``bucket_id``, replayed by ``ezchain_core.bucket``.
    """

    __tablename__ = "agent_buckets"

    agent_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    owner: Mapped[str] = mapped_column(String(120), index=True)
    cap_usd: Mapped[Decimal] = mapped_column(MONEY)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    updated_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)


class WatchlistRow(Base):
    """One watched base token on one chain, keyed by the pair the UI shows.

    The row is an identity, not a price: no market value is cached here, so a watched token
    with no stored snapshot is still a row and can be reported as unknown rather than
    silently dropped from a filtered read. Adding the same pair again is one row.
    """

    __tablename__ = "watchlist"
    __table_args__ = (UniqueConstraint("chain", "base_token", name="uq_watchlist_chain_token"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    chain: Mapped[str] = mapped_column(String(40), index=True)
    base_token: Mapped[str] = mapped_column(String(160), index=True)
    symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class PaperWalletRow(Base):
    """A paper wallet: one settlement account per chain, plus the genesis wallet.

    A wallet is a view over the ledger, never a second accountant. The row declares which
    chain a wallet settles and in which asset; its balance is the sum of the ``cash:USD``
    ledger rows attributed to it. Nothing here caches a balance, and deleting a wallet
    cannot orphan a journal row because the attribution lives on the append-only entry.
    """

    __tablename__ = "paper_wallets"
    __table_args__ = (UniqueConstraint("chain", "asset", name="uq_paper_wallet_chain_asset"),)

    id: Mapped[str] = mapped_column(String(80), primary_key=True, default=new_id)
    chain: Mapped[str] = mapped_column(String(40), index=True)
    asset: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


@event.listens_for(Session, "before_flush")
def _assign_ledger_seqs(session: Session, _flush_context: Any, _instances: Any) -> None:
    """Assign monotonic sequences to new ledger rows before they are flushed.

    Postgres also has an IDENTITY default, but assigning in Python keeps SQLite-based
    tests working and guarantees a stable order within a single transaction. Rows
    that already carry a ``seq`` (backfilled or explicitly provided) are left alone.
    """
    pending = [
        obj
        for obj in session.new
        if isinstance(obj, LedgerEntryRow) and getattr(obj, "seq", None) is None
    ]
    if not pending:
        return
    query = text("SELECT COALESCE(MAX(seq), 0) FROM ledger_entries")
    current = int(session.execute(query).scalar() or 0)
    for obj in pending:
        current += 1
        obj.seq = current


class LedgerPeriodRow(Base):
    """One locked accounting window: the seal over its tape and who closed it.

    A period is a date range, not a derived state. Locking records the entry count and
    chained head of every row in the range, so re-verifying the period re-derives the same
    digest; a write dated inside a locked period is refused. Locks do not overlap per book.
    """

    __tablename__ = "ledger_periods"
    __table_args__ = (
        UniqueConstraint("book", "starts_at", "ends_at", name="uq_ledger_period_range"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    book: Mapped[str] = mapped_column(String(8), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    entry_count: Mapped[int] = mapped_column(Integer)
    seal_head: Mapped[str] = mapped_column(String(64))
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    locked_by_kind: Mapped[str] = mapped_column(String(16))
    locked_by_id: Mapped[str] = mapped_column(String(120))


class TrackedAccountRow(Base):
    """One on-chain account whose balance is verified against a book.

    A tracked account is the chain-side counterpart of the ledger's position accounts in
    one book. It is not a balance and never a second accountant: reconciliation reads the
    chain and compares, and a disagreement quarantines the book on that chain instead of
    rewriting a row.
    """

    __tablename__ = "tracked_accounts"
    __table_args__ = (
        UniqueConstraint("book", "chain", "address", name="uq_tracked_account_book_address"),
    )

    id: Mapped[str] = mapped_column(String(80), primary_key=True, default=new_id)
    book: Mapped[str] = mapped_column(String(8), index=True)
    chain: Mapped[str] = mapped_column(String(40), index=True)
    address: Mapped[str] = mapped_column(String(160))
    label: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class LedgerQuarantineRow(Base):
    """An unresolved chain drift that blocks new risk for one account.

    Quarantine is evidence, not a correction. The ledger row is never rewritten; the
    quarantine names the drift and stays open until an operator clears it. One active
    quarantine per (book, chain, account); cleared rows are kept as history.
    """

    __tablename__ = "ledger_quarantine"
    __table_args__ = (
        Index(
            "uq_quarantine_active",
            "book",
            "chain",
            "account",
            unique=True,
            postgresql_where=text("cleared_at IS NULL"),
            sqlite_where=text("cleared_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    book: Mapped[str] = mapped_column(String(8), index=True)
    chain: Mapped[str] = mapped_column(String(40), index=True)
    account: Mapped[str] = mapped_column(String(160), index=True)
    reason: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cleared_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cleared_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class PaperOrderRow(Base):
    __tablename__ = "paper_orders"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_paper_order_idempotency"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    idempotency_key: Mapped[str] = mapped_column(String(120))
    # SHA-256 of the canonical request payload (chain, token, side, amount,
    # strategy). Binds the idempotency key to the order it represents, so a
    # replay with a different payload is detected instead of silently
    # returning the original order (CONTRACT I9).
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    chain: Mapped[str] = mapped_column(String(40), index=True)
    token_address: Mapped[str] = mapped_column(String(160), index=True)
    side: Mapped[str] = mapped_column(String(8))
    amount_usd: Mapped[Decimal] = mapped_column(MONEY)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reasons: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType, nullable=True)
    quote_kind: Mapped[str | None] = mapped_column(String(24), nullable=True)
    quote_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    # Audit of a paper no-risk funding decision: the trigger, the exact shortfall and the
    # cash before and after the top-up, plus the cap it was measured against. Null when no
    # funding was attempted. It is evidence, never an account; the journal stays the only
    # accountant (CONTRACT I1).
    funding_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    # The sizing decision the gate enforced: resolved amount, effective profile, the
    # limits snapshot and whether the source was a person or a strategy (GH-107).
    policy_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    strategy_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # Who placed the order, decided on the server: ``human`` for the deployment token,
    # ``agent`` for a scoped key (addressed by its key id), ``strategy`` for an engine
    # order (addressed by its strategy id). A row written before these columns existed
    # has no kind, and ``unknown`` is how the read model reports it; it is never filled in
    # from a neighbouring field after the fact.
    actor_kind: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OrderApprovalRow(Base):
    """An agent order held for a person's decision, and the record of that decision.

    Status is one declared lifecycle: ``pending`` (a person must approve or reject),
    ``approved`` (the decision claim, valid for exactly one execution attempt),
    ``rejected`` (a person refused it), ``expired`` (the five-minute window closed),
    ``superseded`` (a newer proposal replaced the same intent), ``executed`` (the stored
    order filled) and ``failed`` (the stored order was refused by the execution path).
    ``pending`` moves only to ``approved``, ``rejected``, ``expired`` or ``superseded``;
    ``approved`` moves only to ``executed`` or ``failed``.

    ``intent`` is the stored order request the approval authorises. The approve route
    executes it, never a body sent with the decision, so what a person approves is what
    the agent proposed. ``risk_decision`` holds the server's own pre-trade verdict and
    reason codes, never text from the proposing agent. ``decided_by_kind``/``decided_by_id``
    name the person who decided, resolved from the authenticated principal.
    """

    __tablename__ = "order_approvals"
    __table_args__ = (UniqueConstraint("order_id", name="uq_order_approval_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("paper_orders.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    intent: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    risk_decision: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    execution_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    decided_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # The person's own words. Kept apart from ``risk_decision`` so a decision note can
    # never be mistaken for the server's risk verdict.
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AutomationSettingRow(Base):
    """One user's automation tier: ``manual`` (agent orders need a person) or ``full_auto``.

    The tier is per user and defaults to ``manual`` for a user with no row. A ``full_auto``
    row is only honoured while an append-only consent record for the same user and the
    current disclosure version exists; a missing or unrecognised tier reads as ``manual``,
    so an unreadable setting never lets an agent order through.
    """

    __tablename__ = "automation_settings"

    user_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    tier: Mapped[str] = mapped_column(String(16), default="manual")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    updated_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)


class RiskLimitSettingRow(Base):
    """One person's ``warn | stop`` choice for one risk-limit code.

    A row is a person's own decision about their own order; the agent and plugins have no
    row because every choice finding refuses automation whatever a person configures.
    A missing row means ``warn``, the decision-3 default. The operator is recorded so a
    change to a limit governing money is attributable and replayable.
    """

    __tablename__ = "risk_limit_settings"
    __table_args__ = (CheckConstraint("mode IN ('warn', 'stop')", name="risk_limit_mode"),)

    user_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    mode: Mapped[str] = mapped_column(String(4))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    updated_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)


class AgentPermissionModeRow(Base):
    """One user's permission mode: ``ask``, ``auto`` or ``read_only``.

    A missing row reads as ``ask``. The mode is the one authority for how an agent call is
    admitted; it never replaces the automation consent a person gave for unattended orders.
    """

    __tablename__ = "agent_permission_modes"

    user_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), default="ask")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    updated_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)


class AgentPermissionDecisionRow(Base):
    """An append-only record of one permission decision on an agent call."""

    __tablename__ = "agent_permission_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(120), index=True)
    effect: Mapped[str] = mapped_column(String(16))
    mode: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(16))
    code: Mapped[str] = mapped_column(String(64))
    amount_usd: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class AutomationConsentRow(Base):
    """An append-only record of a person accepting the full-auto risk disclosure.

    One row per opt-in. It names the user, the disclosure version and text that was
    accepted, and when. A consent is never updated or deleted; withdrawing full-auto
    writes a new ``manual`` setting and leaves this history intact.
    """

    __tablename__ = "automation_consents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(120), index=True)
    tier: Mapped[str] = mapped_column(String(16))
    disclosure_version: Mapped[str] = mapped_column(String(16))
    disclosure_text: Mapped[str] = mapped_column(Text)
    actor_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    acknowledged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, index=True
    )


class PaperFillRow(Base):
    __tablename__ = "paper_fills"
    __table_args__ = (UniqueConstraint("order_id", name="uq_paper_fill_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("paper_orders.id"), index=True)
    chain: Mapped[str] = mapped_column(String(40), index=True)
    token_address: Mapped[str] = mapped_column(String(160), index=True)
    side: Mapped[str] = mapped_column(String(8))
    quantity: Mapped[Decimal] = mapped_column(QUANTITY)
    price_usd: Mapped[Decimal] = mapped_column(PRICE)
    notional_usd: Mapped[Decimal] = mapped_column(MONEY)
    fee_usd: Mapped[Decimal] = mapped_column(MONEY)
    quote_kind: Mapped[str] = mapped_column(String(24))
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


class StrategyRunRow(Base):
    """One decision record. At most one row may claim a strategy's decision window.

    ``decision_window`` names the interval bucket a row decided in, and the unique
    ``(strategy_id, decision_window)`` pair is what makes the append-only log the decision
    claim itself: two evaluators that both passed the interval gate race on this insert,
    and the loser returns the winner's row instead of logging a second decision for one
    window. A row that does not consume the window (interval not elapsed, a fail-closed
    hold) leaves it NULL, and NULLs never collide, so a retry inside the window stays
    possible.
    """

    __tablename__ = "strategy_runs"
    __table_args__ = (
        UniqueConstraint("strategy_id", "decision_window", name="uq_strategy_run_window"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(64))
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    # The trade-policy snapshot this run applied, when the decision was a policy change.
    policy_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Same interval bucket the order idempotency key names, so a run row and the order it
    # produced describe the same window in the same spelling.
    decision_window: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class BacktestRow(Base):
    """An immutable backtest artifact: the request and the result it produced.

    ``strategy_id`` is an opaque historical string, not a foreign key: deleting a
    strategy must never delete or rewrite the measurements that were made from it.
    """

    __tablename__ = "backtests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    strategy_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    request: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class ApiKeyRow(Base):
    """A hashed, scoped agent credential.

    The plaintext token exists only in the creation response. ``token_hash`` is a
    SHA-256 of the token (optionally peppered); the row carries identity, scopes,
    expiry and audit timestamps. One deployment is one paper workspace; a key names
    the agent/user acting inside it.
    """

    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    subject: Mapped[str] = mapped_column(String(120), index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    scopes: Mapped[list[str]] = mapped_column(JSONType, default=list)
    # Per-key state-changing budget, requests per minute. NULL follows the deployment's
    # ``write_rate_limit_per_minute``, which is what a key minted before this column keeps.
    write_rate_limit_per_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # What this key may act on: ``strategy:<id>``, ``token:<chain>:<address>`` or
    # ``chain:<name>``, with ``<kind>:*`` meaning any of that kind. Empty is unrestricted,
    # which is what a key minted before this column keeps.
    allowed_resources: Mapped[list[str]] = mapped_column(JSONType, default=list)
    # A ceiling this key can never exceed, whatever the deployment's own caps are. NULL
    # means the key carries none, so only the global limits apply.
    max_notional_usd: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    # The person the key acts for. ``subject`` names the agent identity; the owner is the
    # user, and it is what automation consent and approval ownership bind to.
    owner: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DevicePairingCodeRow(Base):
    """A one-time code the owner shows to a device that wants to pair.

    The code is a bearer secret with a five-minute life: only its hash is stored, it
    redeems once, and ``device_id`` records which device consumed it. The row carries the
    authority the device will receive (its scope and resource bindings) so the device
    never chooses its own scope at redemption. ``gateway_origin`` names the deployment the
    device is pairing with, so a scanned code cannot silently point elsewhere.
    """

    __tablename__ = "device_pairing_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(120), index=True)
    gateway_origin: Mapped[str] = mapped_column(String(240))
    scope: Mapped[str] = mapped_column(String(20))
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    allowed_strategy_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    allowed_order_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class PairedDeviceRow(Base):
    """One device credential, narrow by construction and revocable on its own.

    A device is never an account and never a deployment token: ``scopes`` holds exactly
    one of ``read``, ``trade-paper`` or ``approve``, ``owner`` is the person who paired it,
    and the resource bindings confine it further. Revocation is a timestamp, so the next
    request and the next stream connection see it without restarting the gateway.
    """

    __tablename__ = "paired_devices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(120), index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    scope: Mapped[str] = mapped_column(String(20))
    allowed_strategy_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    allowed_order_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProviderKeyRow(Base):
    """A user-supplied provider credential, encrypted before it reaches the database.

    The plaintext exists only between the request and the configured secret store. The
    row keeps the ciphertext, a non-reversible fingerprint for display, and the workspace
    that owns it. ``revoked_at`` is what retires a key: a revoked row is never resolved,
    and its ciphertext is cleared once the external copy is deleted. A failed deletion
    leaves the reference in place so the purge can be retried.

    One workspace holds at most one *active* key per provider. The partial unique index
    below is the rule's home: a resolver that picked the newest row would otherwise
    resurrect an older key the moment the newer one was revoked. Retired rows keep their
    history and are outside the index.
    """

    __tablename__ = "provider_keys"
    __table_args__ = (
        Index(
            "uq_provider_keys_active",
            "workspace_id",
            "provider",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(40), index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    secret_ciphertext: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SystemFlagRow(Base):
    """Small persisted operator switches. Values are JSON so a flag can grow fields."""

    __tablename__ = "system_flags"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class MarketSnapshotRow(Base):
    """The latest observation per (chain, token), keyed by its unique index.

    ``market_snapshots.record_snapshot`` upserts on that key, so concurrent writers
    converge on one row. ``observed_at`` orders observations: a write never moves the
    stored mark backwards, and a timestamp ahead of the writer's clock never replaces one.

    The two ``ix_market_snapshot_*_liquidity_order`` indexes carry the stored list's order,
    which is why it can be a bounded read (GH-104); see the note under this class.
    """

    __tablename__ = "market_snapshots"
    __table_args__ = (
        Index("ix_market_snapshot_chain_token", "chain", "token_address", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    chain: Mapped[str] = mapped_column(String(40))
    token_address: Mapped[str] = mapped_column(String(160))
    symbol: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    price_usd: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    liquidity_usd: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    volume_24h_usd: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    price_change_m5: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    price_change_h1: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    price_change_h6: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    price_change_h24: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    # When this process received the observation, kept apart from the source's own
    # ``observed_at`` so a skewed report is auditable without trusting its clock. Null on
    # rows written before the column existed; freshness reads the source timestamp.
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Pair identity carried over from the observation. Null when the source did not
    # report it; never inferred from the symbol or the token address.
    # Two 160-character addresses and a separator. An aptos pair is three 66-character
    # Move addresses and already 200, so 160 silently dropped the whole chain (0031).
    pair_address: Mapped[str | None] = mapped_column(String(400), nullable=True)
    dex: Mapped[str | None] = mapped_column(String(40), nullable=True)
    base_token_address: Mapped[str | None] = mapped_column(String(160), nullable=True)
    quote_token_address: Mapped[str | None] = mapped_column(String(160), nullable=True)
    pair_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)


# Declared after the class so the ordering keys are real mapped columns. They are the stored
# list's order and lead with ``liquidity_usd IS NULL`` instead of ``NULLS LAST``, which the
# two dialects spell differently: one expression both can index and both can order by.
#
# Two of them, because a chain filter and the all-chain page want different leading keys. A
# page for one chain walks the chain-leading one and never looks at another chain's rows; a
# page for every chain walks the global one. Each costs one B-tree entry per upserted row,
# so a market scan now maintains two ordering entries on top of the ``(chain, token_address)``
# key it already maintained.
Index(
    "ix_market_snapshot_liquidity_order",
    MarketSnapshotRow.liquidity_usd.is_(None),
    MarketSnapshotRow.liquidity_usd.desc(),
    MarketSnapshotRow.observed_at.desc(),
    MarketSnapshotRow.id.desc(),
)
Index(
    "ix_market_snapshot_chain_liquidity_order",
    MarketSnapshotRow.chain,
    MarketSnapshotRow.liquidity_usd.is_(None),
    MarketSnapshotRow.liquidity_usd.desc(),
    MarketSnapshotRow.observed_at.desc(),
    MarketSnapshotRow.id.desc(),
)


class MarketCandleRow(Base):
    """One closed OHLCV bar per (chain, token, timeframe, open_time).

    History, not a snapshot: bars are additive and a re-fetch of the same bar updates it
    in place (the venue may revise a just-closed bar). Prices use the exact decimal type so
    an indicator never sees a float, and ``volume`` stays nullable because unknown is not
    zero. The forming bar is never stored — the service drops it before writing.
    """

    __tablename__ = "market_candles"
    __table_args__ = (
        UniqueConstraint(
            "chain",
            "token_address",
            "timeframe",
            "open_time",
            name="uq_market_candle_bar",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    chain: Mapped[str] = mapped_column(String(40))
    token_address: Mapped[str] = mapped_column(String(160))
    pool_address: Mapped[str] = mapped_column(String(160))
    timeframe: Mapped[str] = mapped_column(String(8))
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[Decimal] = mapped_column(PRICE)
    high: Mapped[Decimal] = mapped_column(PRICE)
    low: Mapped[Decimal] = mapped_column(PRICE)
    close: Mapped[Decimal] = mapped_column(PRICE)
    volume: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ProtectionArmRow(Base):
    """One manually armed protection order for an open paper position.

    Parameters live in ``params`` (validated by core and replayed from it).
    Trailing peaks and ladder progress are persisted here, so every trigger is
    computable from persisted inputs (CONTRACT I9). The close itself journals
    via the single paper order path; this table never holds money state.
    """

    __tablename__ = "protection_arms"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    chain: Mapped[str] = mapped_column(String(40), index=True)
    token_address: Mapped[str] = mapped_column(String(160), index=True)
    token_symbol: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16), default="armed", index=True)
    params: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    peak_usd: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    triggered_levels: Mapped[list[int]] = mapped_column(JSONType, default=list)
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    profile_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ProtectionProfileRow(Base):
    """A reusable protection preset. Chain null means the profile is global."""

    __tablename__ = "protection_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120))
    chain: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(16))
    params: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    rules: Mapped[list[str]] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ProtectionEventRow(Base):
    """Append-only audit trail for one protection arm.

    One row per transition (armed, updated, hold reason, trigger, reject,
    cancel, expire). ``seq`` is monotonic within an arm, so the trail has a
    total order even when two observations share a timestamp. Rows are never
    updated or deleted; the ORM refuses both, and the HTTP surface has no
    mutation route. The arm's story is replayable from this table plus the arm
    row itself (CONTRACT I9).
    """

    __tablename__ = "protection_events"
    __table_args__ = (UniqueConstraint("arm_id", "seq", name="uq_protection_event_seq"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    arm_id: Mapped[str] = mapped_column(String(36), index=True)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(16), index=True)
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    mark: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class ExitProfileDraftRow(Base):
    """One exit profile an agent or person proposed, and the person's decision.

    A draft is not a profile: nothing can arm from it, and only an approve call creates
    the profile row. ``payload`` is the validated profile request, so the approval card
    shows exactly what would be saved. A pending row has no ``decided_by`` and no
    ``profile_id``; the decision is written once and never rewritten.
    """

    __tablename__ = "exit_profile_drafts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'saved', 'approved', 'rejected')",
            name="exit_profile_draft_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    request: Mapped[str] = mapped_column(String(500))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    source: Mapped[str] = mapped_column(String(16), default="agent")
    profile_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_by_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    decided_by_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class MarketEventRow(Base):
    """One normalised market observation, as ``ezchain_core.MarketEvent`` writes it.

    The primary key is the contract's own idempotency identity
    ``(source name, pair, source timestamp)`` — the triple replay dedupes on — so a repeat
    of an observation cannot become a second row. Every key column is part of the key, which
    is also what lets a Timescale hypertable partition on ``source_observed_at`` without
    losing uniqueness.

    ``source_observed_at`` is when the *source* says the observation happened and is what
    retention ages on; ``observed_at`` is the ingest clock. Freshness is never stored: a
    reader derives age and staleness from the source timestamp against its own clock
    (CONTRACT I9).
    """

    __tablename__ = "market_events"
    __table_args__ = (
        Index("ix_market_events_pair_at", "pair", "source_observed_at"),
        Index("ix_market_events_chain_venue_at", "chain", "venue", "source_observed_at"),
    )

    source_name: Mapped[str] = mapped_column(String(120), primary_key=True)
    pair: Mapped[str] = mapped_column(String(160), primary_key=True)
    source_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    chain: Mapped[str] = mapped_column(String(40))
    venue: Mapped[str] = mapped_column(String(40))
    price: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    size: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    direction: Mapped[str | None] = mapped_column(String(4), nullable=True)
    units: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    schema_version: Mapped[int] = mapped_column(Integer)


class MarketOutboxRow(Base):
    """A market observation queued for downstream consumers, in the writing transaction.

    Written with the event row, so a consumer is never told about an observation that was
    rolled back and a committed observation always has its message. ``published_at`` is the
    relay's proof of delivery; an unpublished row is never pruned, because dropping it would
    lose evidence that committed.
    """

    __tablename__ = "market_outbox"
    __table_args__ = (
        Index(
            "ix_market_outbox_pending",
            "created_at",
            postgresql_where=text("published_at IS NULL"),
            sqlite_where=text("published_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    topic: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class DiscoveryFilterPresetRow(Base):
    """A saved discovery filter preset.

    Stores only filter values (no market data). Used by the discovery UI/API to reuse
    common new-pair screens.
    """

    __tablename__ = "discovery_filter_presets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120))
    chain: Mapped[str] = mapped_column(String(40), default="all")
    min_age_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_age_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_liquidity_usd: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    min_volume_usd: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    min_change_pct: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    max_change_pct: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    safety_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AlertRuleRow(Base):
    """A user-defined alert rule evaluated against observed market data.

    The rule stores only the condition and identity; it never stores a price. Evaluation
    reads the latest market snapshot and records an event, so a missing or stale source is
    reported as an unknown/failure event rather than a false trigger.
    """

    __tablename__ = "alert_rules"
    __table_args__ = (
        Index("ix_alert_rules_enabled", "enabled"),
        Index("ix_alert_rules_chain_token", "chain", "token_address"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    chain: Mapped[str] = mapped_column(String(40))
    token_address: Mapped[str] = mapped_column(String(160))
    # price_usd | price_change_pct | volume_usd
    metric: Mapped[str] = mapped_column(String(40))
    # above | below
    operator: Mapped[str] = mapped_column(String(16))
    threshold: Mapped[Decimal] = mapped_column(PRICE)
    # Window for percent-change rules (seconds). Null for absolute price/volume rules.
    window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=0)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AlertEventRow(Base):
    """An append-only history record of an alert rule evaluation.

    A triggered event means the condition was met on observed data. A failed event means the
    rule could not be evaluated honestly (missing/stale/unknown data) and carries a reason code;
    it is never a trigger.
    """

    __tablename__ = "alert_events"
    __table_args__ = (
        Index("ix_alert_events_rule_created", "rule_id", "created_at"),
        Index("ix_alert_events_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    rule_id: Mapped[str] = mapped_column(String(36), ForeignKey("alert_rules.id"), index=True)
    # triggered | failed
    status: Mapped[str] = mapped_column(String(16))
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message: Mapped[str] = mapped_column(Text)
    observed_value: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    threshold: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class KeyRotationAuditRow(Base):
    """One append-only line for a Red signing-key action.

    Public metadata only: handle ids, owners, actors and SHA-256 fingerprints. There is
    no column a key, seed or passphrase could be stored in, and the row is never updated
    or deleted (the ORM seam refuses both).
    """

    __tablename__ = "key_rotation_audit"
    __table_args__ = (Index("ix_key_rotation_audit_owner_recorded", "owner", "recorded_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    action: Mapped[str] = mapped_column(String(40), index=True)
    owner: Mapped[str] = mapped_column(String(120), index=True)
    actor: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    old_handle_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    old_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_handle_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    new_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AppendOnlyViolation(RuntimeError):
    """A caller tried to mutate or delete a protection audit row."""


def lock_protection_arm(session: Session, arm_id: str) -> None:
    """Serialize event appends for one arm before reading ``MAX(seq)``.

    Postgres takes a row lock on the arm. SQLite ignores ``FOR UPDATE``, so a
    no-op update there takes the database write lock instead. Without this,
    two transactions read the same maximum and the loser's unique-constraint
    failure rolls back its arm edit along with its rejected event.
    """
    if session.get_bind().dialect.name == "sqlite":
        session.execute(
            update(ProtectionArmRow)
            .where(ProtectionArmRow.id == arm_id)
            .values(id=ProtectionArmRow.id)
        )
    else:
        session.execute(
            select(ProtectionArmRow.id).where(ProtectionArmRow.id == arm_id).with_for_update()
        )


def next_protection_event_seq(session: Session, arm_id: str) -> int:
    """The next per-arm sequence, allocated while the arm row is locked."""
    lock_protection_arm(session, arm_id)
    return (
        int(
            session.execute(
                text("SELECT COALESCE(MAX(seq), 0) FROM protection_events WHERE arm_id = :arm_id"),
                {"arm_id": arm_id},
            ).scalar()
            or 0
        )
        + 1
    )


@event.listens_for(Session, "before_flush")
def _assign_protection_event_seqs(session: Session, _flush_context: Any, _instances: Any) -> None:
    """Assign a per-arm monotonic sequence before the rows reach the database.

    The ledger uses the same strategy: assign in Python so SQLite tests and
    Postgres agree, and so the order is stable inside one transaction. Rows
    that already carry a ``seq`` (the service allocates one under the arm lock)
    are left alone.
    """
    pending = [
        obj
        for obj in session.new
        if isinstance(obj, ProtectionEventRow) and getattr(obj, "seq", None) is None
    ]
    if not pending:
        return
    highest: dict[str, int] = {}
    for obj in pending:
        if obj.arm_id not in highest:
            highest[obj.arm_id] = next_protection_event_seq(session, obj.arm_id)
        else:
            highest[obj.arm_id] += 1
        obj.seq = highest[obj.arm_id]


@event.listens_for(Session, "before_flush")
def _reject_protection_event_mutations(
    session: Session, _flush_context: Any, _instances: Any
) -> None:
    """Keep the audit trails append-only at the ORM seam."""
    for obj in session.deleted:
        if isinstance(obj, ProtectionEventRow):
            raise AppendOnlyViolation("protection events are append-only and cannot be deleted")
        if isinstance(obj, KeyRotationAuditRow):
            raise AppendOnlyViolation("key rotation audit lines are append-only")
    for obj in session.dirty:
        if isinstance(obj, ProtectionEventRow) and session.is_modified(obj):
            raise AppendOnlyViolation("protection events are append-only and cannot be updated")
        if isinstance(obj, KeyRotationAuditRow) and session.is_modified(obj):
            raise AppendOnlyViolation("key rotation audit lines are append-only")


@event.listens_for(Session, "do_orm_execute")
def _reject_protection_event_bulk_mutations(state: ORMExecuteState) -> None:
    """Reject bulk ``UPDATE``/``DELETE`` statements aimed at the audit trail.

    ``session.execute(update(...))`` and ``session.execute(delete(...))`` do
    not populate ``session.dirty`` or ``session.deleted``, so the ``before_flush``
    guard above never sees them. The statement itself is the only signal.
    """
    statement = state.statement
    if not isinstance(statement, (Update, Delete)):
        return
    verb = "updated" if isinstance(statement, Update) else "deleted"
    if statement.table.compare(ProtectionEventRow.__table__):
        raise AppendOnlyViolation(f"protection events are append-only and cannot be {verb}")
    if statement.table.compare(KeyRotationAuditRow.__table__):
        raise AppendOnlyViolation(f"key rotation audit lines are append-only and cannot be {verb}")


# Register the metadata alert tables with the same Base the migrations compare against.
from .services.alerts import models as _metadata_alerts  # noqa: E402,F401
