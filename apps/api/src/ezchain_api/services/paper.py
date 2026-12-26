# SPDX-License-Identifier: AGPL-3.0-or-later
"""Paper order service and ledger-derived read models.

The ledger is the only accountant (CONTRACT I1). An order is claimed by its unique
idempotency key, risk is evaluated before any fill, and the order, fill and ledger journal
commit in one transaction. Cash, positions and PnL are projected by replaying ledger
entries, never read from a mutable scalar.

Every sell is bounded by the held quantity and can never open a short. A reduce-only exit
— a sell explicitly flagged ``reduce_only``, or one whose requested size clamps to the
whole position — bypasses entry-only gates: its executable sell quote is the exit's
price, so a missing or stale market mark may not trap the position. Settlement routing is
an entry gate too: a sell settles to its chain's wallet when that wallet is valid and to
the settlement wallet otherwise, so a missing or wrong-asset wallet cannot trap an exit
either. Exit integrity still fails closed: a held position, a fresh quote, an executable
route and a quantity no larger than the position are all required, and a sell with no
route is persisted as ``EXIT_NO_ROUTE`` with its quote evidence.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation, localcontext
from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ezchain_adapters import CHAINS, AdapterError, DexScreenerClient, NoRoute, QuoteRouter
from ezchain_core import (
    CHOICE_REASON_CODES,
    MARK_FUTURE_SKEW_SECONDS,
    PROFILE_RANK,
    TRADE_RISK_PROFILES,
    ChoicePolicy,
    CostPreview,
    FreshnessPolicy,
    LedgerEntry,
    MarkStatus,
    OrderRequest,
    PolicyLimits,
    PositionState,
    PositionView,
    Quote,
    RiskDecision,
    RiskLimits,
    RiskReason,
    SourceRef,
    TakeProfitTarget,
    TokenSnapshot,
    TradeRiskProfile,
    classify_reasons,
    evaluate_order,
    genesis_entries,
    preview_cost,
    replay_position,
    utcnow,
)
from ezchain_core.execution import Fill, Intent, Journal, Order
from ezchain_core.ledger import (
    BOOK_PAPER,
    BOOKS,
    book_for_mode,
    cash_account,
    funding_entries,
    position_account,
)
from ezchain_core.money import MONEY_QUANTUM, exact_product
from ezchain_core.paper_price import cap_paper_quote
from ezchain_core.protection import ProtectionValidationError, validate_arm
from ezchain_core.reason_codes import message_for
from ezchain_core.risk import price_conflict
from ezchain_executor import ExecutionPipeline, KillSwitch
from ezchain_executor.agent_scope import OrderScopeRefused

from ..actor import (
    ACTOR_AGENT,
    ACTOR_DEVICE,
    ACTOR_HUMAN,
    ACTOR_STRATEGY,
    ACTOR_UNKNOWN,
    UNKNOWN_ACTOR,
    OrderActor,
)
from ..config import Settings, get_settings
from ..models import (
    LedgerEntryRow,
    MarketSnapshotRow,
    OrderApprovalRow,
    PaperFillRow,
    PaperOrderRow,
    PaperWalletRow,
    ProtectionArmRow,
    StrategyRow,
    new_id,
)
from ..native import quantize_money
from ..offload import on_worker
from . import (
    agent_permissions,
    approvals,
    buckets,
    ledger_periods,
    ledger_seal,
    market_snapshots,
    onchain,
    pnl,
    risk,
    trade_policy,
)
from .account_lock import lock_paper_account
from .ledger_write import append_group
from .system_flags import read_kill_switch

GENESIS_GROUP = "genesis"
TOPUP_TRIGGER = "INSUFFICIENT_CASH"
_TOPUP_LOGGER = logging.getLogger("ezchain.paper.topup")
logger = logging.getLogger(__name__)


def _funding_audit(
    order_id: str,
    cash_before: Decimal,
    cash_after: Decimal,
    shortfall: Decimal,
    settings: Settings,
    trigger: str,
) -> dict[str, Any]:
    """The persisted evidence for one no-risk funding decision.

    The funding journal group already carries the exact shortfall as money. These fields
    complete the audit with the trigger and the cash before and after; they are recorded on
    the order and never read back as an account (CONTRACT I1).
    """
    return {
        "trigger": trigger,
        "shortfall_usd": str(shortfall),
        "cash_before_usd": str(cash_before),
        "cash_after_usd": str(cash_after),
        "cap_usd": str(settings.paper_no_risk_topup_cap_usd),
        "group_id": f"funding:{order_id}",
    }


def _alert_topup_cap(order_id: str, shortfall: Decimal, cap: Decimal) -> None:
    """Emit the cap alert when a shortfall reaches or exceeds the top-up cap.

    The refusal is also persisted with the stable reason ``TOPUP_CAP_REACHED``, which drives
    ``ezchain_paper_rejects_total`` and the operator's rejection alert feed. This structured
    line gives the same event a named source for log-based alert rules.
    """
    _TOPUP_LOGGER.warning(
        "paper_topup_cap_reached order_id=%s shortfall_usd=%s cap_usd=%s",
        order_id,
        shortfall,
        cap,
    )


# Per-request flag recording whether the last ``place_order`` call created a new
# order row (True) or replayed an existing one (False). A context variable keeps
# it correct under concurrent async requests.
_ORDER_CREATED: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "paper_order_created", default=False
)
# The stored order an approved execution is continuing. When set, the order row already
# exists (it was claimed when the agent proposed it) and must be reused, not re-claimed:
# the idempotency key names one order, and that order is what a person approved.
_RESUMING: contextvars.ContextVar[PaperOrderRow | None] = contextvars.ContextVar(
    "paper_resuming_order", default=None
)


def last_created() -> bool:
    """Whether the most recent place_order call created a new order."""
    return _ORDER_CREATED.get()


def resolve_actor(session: Session, payload: OrderRequest, actor: OrderActor | None) -> OrderActor:
    """The placing principal for one order, from facts the server holds.

    Strategy attribution wins: the engine is the only caller that sets ``strategy_id`` (the
    manual and MCP routes refuse the field), so an order that carries one was placed by
    that strategy no matter what a caller passed. The strategy row also carries the
    principal that created it, so the automation tier is the creator's — an agent-created
    strategy is an agent's automation, while a person-created one is not gated. A strategy
    whose provenance is unknown keeps the strategy actor and is treated as automation.
    Otherwise the API edge supplies the authenticated principal, and a caller with no
    principal is recorded as unknown.
    """
    if payload.strategy_id is not None:
        strategy = session.get(StrategyRow, payload.strategy_id)
        if strategy is not None and strategy.created_by_kind in (ACTOR_AGENT, ACTOR_HUMAN):
            creator_id = strategy.created_by_id or ""
            return OrderActor(
                ACTOR_STRATEGY,
                payload.strategy_id,
                owner=strategy.created_by_owner or creator_id or None,
                creator_kind=strategy.created_by_kind,
            )
        return OrderActor(ACTOR_STRATEGY, payload.strategy_id)
    if actor is None or actor.kind == ACTOR_UNKNOWN:
        return UNKNOWN_ACTOR
    return actor


# The warnings paper mode owes a caller it cannot attribute. Every other choice limit is
# the account's own policy and needs a person the server can prove.
_UNATTRIBUTED_WARNINGS = frozenset(
    {"SAFETY_FLAGGED", "SAFETY_UNKNOWN", "SAFETY_CHECK_DEFERRED", "SAFETY_UNVERIFIED"}
)


def _choice_policy(settings: Settings, session: Session, placed_by: OrderActor) -> ChoicePolicy:
    """The warn|stop policy that applies to one caller.

    A person's saved modes are read for the actor the server proved; automation has no
    such setting. An unattributed caller is not a person the server can prove, so it
    keeps every choice limit at ``stop`` and may pass only the token-safety warning:
    paper mode still owes that one to whoever is trading, but the account's caps are not
    a promise an anonymous request can spend.
    """
    policy = risk.choice_policy(settings, session=session, owner=placed_by.principal)
    if placed_by.kind != ACTOR_UNKNOWN:
        return policy
    overrides = dict(policy.overrides)
    for code in CHOICE_REASON_CODES:
        if code not in _UNATTRIBUTED_WARNINGS:
            overrides[code] = "stop"
    return ChoicePolicy(overrides=overrides)


def _choice_verdict(
    findings: list[RiskReason] | tuple[RiskReason, ...],
    placed_by: OrderActor,
    settings: Settings,
    session: Session,
) -> tuple[list[RiskReason], list[RiskReason]]:
    """Split gate findings into refusals and warnings for one caller.

    A person, or the person's own paired device acting for them, is the only caller who
    may pass a warning. An agent, a strategy or a plugin is held at the limit, because
    none of them can accept a risk the user did not approve. An unattributed caller is a
    person only for the token-safety warning (see :func:`_choice_policy`). Integrity
    findings refuse for everybody.
    """
    decision = classify_reasons(
        findings,
        automated=placed_by.kind not in (ACTOR_HUMAN, ACTOR_DEVICE, ACTOR_UNKNOWN),
        policy=_choice_policy(settings, session, placed_by),
    )
    return list(decision.reasons), list(decision.warnings)


def requires_automation_gate(placed_by: OrderActor) -> bool:
    """Whether this order is automation whose user must have consented.

    One home for the predicate: the same rule decides a trade here and a configure in
    ``agent_permissions``. It is re-exported from this module because the order path and
    its tests have always read it here.
    """
    return agent_permissions.requires_automation_gate(placed_by)


POSITION_PREFIX = "position:"
SHARE_QUANTUM = Decimal("0.01")
# Token quantities are stored at 18 decimal places (models.QUANTITY). A percent exit is
# quantized to that same ledger scale, never coarser, so a dust position survives.
QUANTITY_QUANTUM = Decimal(1).scaleb(-18)
# The ledger sums money exactly. Python's default decimal context carries 28 significant
# digits, which is a display precision: SQLite stores money as TEXT and keeps the
# unrounded value of a division, so a few hundred rows can need more digits than that.
# Summing cash and its wallet buckets at this precision makes the buckets an exact
# partition of cash, independent of order (CONTRACT I1).
LEDGER_PRECISION = 60
SETTLEMENT_CHAIN = "settlement"
# How far an observation may run ahead of the reader's clock before it stops being a
# tolerated skew and becomes an unusable (unknown) mark. The bound lives in core so the
# writer, this read model and the risk gate share one value; a far-future legacy row is
# reported unknown rather than "future", so it cannot freeze a position's price.
FUTURE_SKEW_SECONDS = MARK_FUTURE_SKEW_SECONDS
SETTLEMENT_ASSET = "USD"
# Deterministic ids keep the genesis wallet stable across a migration, a restart and a
# second process. A wallet is addressed by its chain, which is unique per asset.
SETTLEMENT_WALLET_ID = "paper-wallet:settlement"
WALLET_PREFIX = "paper-wallet:"
# The read-model bucket for cash whose attributed wallet id has no row. It is not a
# wallet: it exists so the wallet list stays a complete partition of the cash account.
UNALLOCATED_CHAIN = "unallocated"
UNALLOCATED_LABEL = "Unallocated paper cash"


# ---------------------------------------------------------------------------
# Genesis and replay
# ---------------------------------------------------------------------------


def ensure_genesis(session: Session, starting_cash_usd: Decimal, *, book: str = BOOK_PAPER) -> None:
    """Create a book's genesis journal exactly once, keyed by its group id.

    The paper wallets are seeded first, so the starting cash can be attributed to the
    genesis wallet in the same journal that creates it. A wallet is a view over the
    ledger: the cash account and every existing read model keep working unchanged. The
    group id is the same in each book; the book column is what keeps them apart.
    """
    ensure_wallets(session)
    existing = session.scalar(
        select(LedgerEntryRow.id)
        .where(LedgerEntryRow.group_id == GENESIS_GROUP, LedgerEntryRow.book == book)
        .limit(1)
    )
    if existing is not None:
        return
    for entry in genesis_entries(starting_cash_usd):
        row = entry.to_row(GENESIS_GROUP)
        row["book"] = book
        if row["account"] == cash_account():
            row["wallet_id"] = SETTLEMENT_WALLET_ID
        session.add(LedgerEntryRow(**row))
    try:
        ledger_seal.commit(session)
    except IntegrityError:
        # A concurrent first boot won the partial unique index. Its genesis is the
        # only one; this transaction wrote nothing. Re-read to prove it exists rather
        # than swallowing an unrelated integrity failure.
        session.rollback()
        if (
            session.scalar(
                select(LedgerEntryRow.id)
                .where(
                    LedgerEntryRow.group_id == GENESIS_GROUP,
                    LedgerEntryRow.book == book,
                )
                .limit(1)
            )
            is None
        ):
            raise


# ---------------------------------------------------------------------------
# Paper wallets
# ---------------------------------------------------------------------------


def _seeded_wallets() -> list[tuple[str, str, str, str]]:
    """The wallets this deployment declares: one settlement wallet per capable chain.

    The registry owns the chain list, so adding a chain adds its wallet on the next boot
    without a migration. Each wallet settles in the ledger's settlement asset; a wallet
    that declares anything else is refused at the order edge, never silently coerced.
    """
    rows = [(SETTLEMENT_WALLET_ID, SETTLEMENT_CHAIN, SETTLEMENT_ASSET, "Paper settlement")]
    for meta in sorted(CHAINS, key=lambda chain: chain.id):
        if meta.paper_execute:
            rows.append(
                (
                    f"{WALLET_PREFIX}{meta.id}",
                    meta.id,
                    SETTLEMENT_ASSET,
                    f"{meta.name} paper wallet",
                )
            )
    return rows


def ensure_wallets(session: Session) -> None:
    """Insert any declared wallet that is missing, exactly once.

    Idempotent and safe to call on every boot and every order. A concurrent insert loses
    the unique constraint and re-reads rather than failing a request; an unrelated
    integrity error is re-raised. Reads never call this: declaring a wallet writes no
    money, but a GET must not write at all.
    """
    existing = set(session.scalars(select(PaperWalletRow.id)))
    pending = [row for row in _seeded_wallets() if row[0] not in existing]
    if not pending:
        return
    for wallet_id, chain, asset, label in pending:
        session.add(PaperWalletRow(id=wallet_id, chain=chain, asset=asset, label=label))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = set(session.scalars(select(PaperWalletRow.id)))
        if any(row[0] not in existing for row in pending):
            raise


def wallet_for_chain(session: Session, chain: str) -> tuple[PaperWalletRow | None, str | None]:
    """The wallet that settles an order on ``chain``, or a typed refusal.

    Returns ``(wallet, None)`` when a wallet settles in the ledger's asset. An unknown
    chain, and a wallet declaring a different settlement asset, are both refusals with
    their own reason code: an unattributable settlement is never guessed.
    """
    rows = list(session.scalars(select(PaperWalletRow).where(PaperWalletRow.chain == chain)))
    if not rows:
        return None, "WALLET_UNKNOWN"
    for row in rows:
        if row.asset == SETTLEMENT_ASSET:
            return row, None
    return rows[0], "SETTLEMENT_ASSET_UNKNOWN"


@dataclass(frozen=True)
class WalletView:
    """One paper wallet's identity and ledger-derived settlement balance.

    ``id`` is null for the ``unallocated`` bucket: that row is not a wallet, it keeps
    cash attributed to a wallet id whose row no longer exists.
    """

    id: str | None
    chain: str
    asset: str
    label: str
    balance_usd: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "chain": self.chain,
            "asset": self.asset,
            "label": self.label,
            "balance_usd": str(self.balance_usd),
            "mode": "paper",
        }


def wallet_views(session: Session, replay: Replay | None = None) -> list[WalletView]:
    """Every declared wallet plus an unallocated bucket, with ledger-derived balances.

    Balances come from ``Replay.wallet_cash``: the same Python ``Decimal`` pass that
    computes the account's cash, never a SQL aggregate. SQLite stores money as TEXT, so
    ``SUM()`` would coerce every row to a float and the wallets would no longer add up to
    the account to the last unit (CONTRACT I1). A caller that already replayed the ledger
    passes its ``Replay`` so one request reads the journal once.

    The returned rows are a complete partition of the cash account. Cash attributed to a
    wallet id whose row is gone is reported in one labelled ``unallocated`` row with a
    null id, so ``sum(balance_usd)`` still equals ``cash_usd`` instead of silently
    dropping money. The bucket is a read model, never a wallet.
    """
    rows = list(session.scalars(select(PaperWalletRow)))
    rows.sort(key=lambda row: (row.chain != SETTLEMENT_CHAIN, row.chain))
    balances = (replay if replay is not None else _replay(_ledger_rows(session))).wallet_cash
    views = [
        WalletView(
            id=row.id,
            chain=row.chain,
            asset=row.asset,
            label=row.label,
            balance_usd=balances.get(row.id, Decimal(0)),
        )
        for row in rows
    ]
    declared = {row.id for row in rows}
    with localcontext() as context:
        context.prec = LEDGER_PRECISION
        unattributed = sum(
            (balance for wallet_id, balance in balances.items() if wallet_id not in declared),
            Decimal(0),
        )
    if unattributed != 0:
        views.append(
            WalletView(
                id=None,
                chain=UNALLOCATED_CHAIN,
                asset=SETTLEMENT_ASSET,
                label=UNALLOCATED_LABEL,
                balance_usd=unattributed,
            )
        )
    return views


def wallets(session: Session) -> list[dict[str, Any]]:
    """The paper wallets as API rows, settlement first and an unallocated bucket last."""
    return [view.to_dict() for view in wallet_views(session)]


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _ledger_rows(session: Session, book: str = BOOK_PAPER) -> list[LedgerEntryRow]:
    """One book's tape. A paper read never sees a live row, whatever else is in the table."""
    return list(
        session.scalars(
            select(LedgerEntryRow).where(LedgerEntryRow.book == book).order_by(LedgerEntryRow.seq)
        )
    )


def _domain_entry(row: LedgerEntryRow) -> LedgerEntry:
    return LedgerEntry(
        account=row.account,
        asset=row.asset,
        amount=row.amount,
        usd_value=row.usd_value,
        kind=row.kind,
    )


@dataclass(frozen=True)
class Replay:
    cash: Decimal
    realized: Decimal
    daily_realized: Decimal
    positions: dict[str, tuple[Decimal, Decimal]]
    realized_by_account: dict[str, Decimal]
    # Cash per settlement wallet, bucketed in the same pass as ``cash``. A row without
    # an attribution (written before wallets existed) belongs to the genesis wallet.
    wallet_cash: dict[str, Decimal]
    # Cash per agent bucket, bucketed in the same pass. A cash leg with no bucket
    # attribution belongs to no bucket: only an agent's attributed legs move its
    # deployment, and a person's cash is never charged to an agent.
    bucket_cash: dict[str, Decimal]
    # Open shares of each position account, per owner, derived from the journal: a buy's
    # shares belong to the bucket its cash legs name (``None`` for no bucket — a person's
    # own position), and an exit consumes the shares it sells. This is what decides who
    # receives an exit's cash: the bucket that owns the position, never the caller.
    position_claims: dict[str, dict[str | None, Decimal]]


def _sell_attribution(claims: dict[str | None, Decimal], quantity: Decimal) -> str | None:
    """The bucket that receives this exit's proceeds, or ``None`` for an unowned exit.

    Attribution follows the position, not the placing actor. A position one bucket owns
    credits that bucket however the exit was placed — a person closing an agent's position,
    another agent closing it, or a protection arm whose actor is unknown. A position no
    bucket owns credits nobody, so an agent that sells a person's position cannot spend
    cash it never put up.

    A sale spanning two owners has no honest single recipient, so its proceeds are left
    unattributed: the deployment stays high and the cap stays tight, which is the
    fail-closed answer when the money cannot be assigned to one bucket.
    """
    if quantity <= 0:
        return None
    covering = [
        owner
        for owner, held in claims.items()
        if owner is not None and held >= quantity - MONEY_QUANTUM
    ]
    return covering[0] if len(covering) == 1 else None


def _apply_sale(
    claims: dict[str | None, Decimal], quantity: Decimal, bucket_id: str | None
) -> None:
    """Book a sale of ``quantity`` shares against the owner the proceeds went to.

    The attributed bucket gives up the shares it sold, so its claim never outlives its
    position. An unattributed sale spends the unowned shares first and then the buckets in
    a fixed order: a sale the books cannot attribute must not leave a bucket holding shares
    it no longer has, or a later exit would credit it cash it never put up.
    """
    remaining = quantity
    order: list[str | None] = [bucket_id] if bucket_id is not None else []
    order.append(None)
    order.extend(sorted(owner for owner in claims if owner is not None and owner != bucket_id))
    for owner in order:
        if remaining <= 0:
            return
        held = claims.get(owner, Decimal(0))
        if held <= 0:
            continue
        take = min(held, remaining)
        claims[owner] = held - take
        remaining -= take


def group_position_delta(rows: list[LedgerEntryRow]) -> Decimal:
    """The trade result of one order group: its cash delta plus its position delta.

    A group without a position leg (genesis) is not a trade and therefore contributes
    nothing. A buy group's result is ``-fee``; a sell group's result is
    ``proceeds - cost_basis - fee``. This is additive across groups, so it does not depend
    on replay order and reconciles with cash plus the cost basis of open positions.
    """
    position_rows = [row for row in rows if row.account.startswith(POSITION_PREFIX)]
    if not position_rows:
        return Decimal(0)
    cash_delta = sum((row.usd_value for row in rows if row.account == cash_account()), Decimal(0))
    return cash_delta + sum((row.usd_value for row in position_rows), Decimal(0))


def ledger_rows(session: Session) -> list[LedgerEntryRow]:
    """Every ledger entry in journal order (oldest first). Public read-only access."""
    return _ledger_rows(session)


def project_ledger(rows: list[LedgerEntryRow], *, day_start: datetime | None = None) -> Replay:
    """Project cash, positions and realized PnL from ledger rows (CONTRACT I1)."""
    return _replay(rows, day_start=day_start)


def _replay(rows: list[LedgerEntryRow], *, day_start: datetime | None = None) -> Replay:
    """Project balances, positions and realized PnL from ledger rows.

    Per-position net realized is derived per order group: a group's cash deltas plus its
    position delta equal the trade's result after fees (negative fees on a buy). This is
    additive, so it does not depend on replay order and reconciles with cash + mark.

    ``cash`` and ``wallet_cash`` are accumulated in one pass at ``LEDGER_PRECISION`` so the
    wallet buckets are an exact partition of the cash account: the wallet rows add up to
    the account figure to the last digit, and no SQL aggregate ever re-sums them.
    """
    cash = Decimal(0)
    wallet_cash: dict[str, Decimal] = {}
    bucket_cash: dict[str, Decimal] = {}
    groups: dict[str, list[LedgerEntryRow]] = {}
    position_entries: dict[str, list[LedgerEntry]] = {}

    with localcontext() as context:
        context.prec = LEDGER_PRECISION
        for row in rows:
            if row.account == cash_account():
                cash += row.usd_value
                wallet = row.wallet_id or SETTLEMENT_WALLET_ID
                wallet_cash[wallet] = wallet_cash.get(wallet, Decimal(0)) + row.usd_value
                if row.bucket_id is not None:
                    bucket_cash[row.bucket_id] = (
                        bucket_cash.get(row.bucket_id, Decimal(0)) + row.usd_value
                    )
            groups.setdefault(row.group_id, []).append(row)
            if row.account.startswith(POSITION_PREFIX):
                position_entries.setdefault(row.account, []).append(_domain_entry(row))

    positions = {account: replay_position(entries) for account, entries in position_entries.items()}

    # Who owns the open shares of each position. The journal already decided it: a group's
    # cash legs name the bucket, and that is the bucket whose trade the shares belong to.
    # Replaying this is what makes an exit's attribution a fact about the position rather
    # than about the caller, and it survives a restart because it reads the same rows.
    position_claims: dict[str, dict[str | None, Decimal]] = {}
    for group in groups.values():
        position_rows = [row for row in group if row.account.startswith(POSITION_PREFIX)]
        if not position_rows:
            continue
        named = {
            row.bucket_id
            for row in group
            if row.account == cash_account() and row.bucket_id is not None
        }
        bucket_id = named.pop() if len(named) == 1 else None
        for row in position_rows:
            claims = position_claims.setdefault(row.account, {})
            if row.amount > 0:
                claims[bucket_id] = claims.get(bucket_id, Decimal(0)) + row.amount
            elif row.amount < 0:
                _apply_sale(claims, -row.amount, bucket_id)

    realized_by_account: dict[str, Decimal] = {}
    daily = Decimal(0)
    for group in groups.values():
        position_rows = [row for row in group if row.account.startswith(POSITION_PREFIX)]
        if not position_rows:
            continue
        delta = group_position_delta(group)
        for row in position_rows:
            realized_by_account[row.account] = (
                realized_by_account.get(row.account, Decimal(0)) + delta
            )
        if day_start is not None:
            stamps = [_aware(row.created_at) for row in group]
            observed = min((stamp for stamp in stamps if stamp is not None), default=None)
            if observed is not None and observed >= day_start:
                daily += delta

    return Replay(
        cash=cash,
        realized=sum(realized_by_account.values(), Decimal(0)),
        daily_realized=daily,
        positions=positions,
        realized_by_account=realized_by_account,
        wallet_cash=wallet_cash,
        bucket_cash=bucket_cash,
        position_claims=position_claims,
    )


def _open_positions(replay: Replay) -> int:
    return sum(1 for quantity, _ in replay.positions.values() if quantity > 0)


def _split_position_account(account: str) -> tuple[str, str]:
    chain, _, token = account[len(POSITION_PREFIX) :].partition(":")
    return chain, token


def risk_account(
    session: Session, *, book: str, max_age_seconds: float
) -> tuple[Decimal | None, int, Decimal]:
    """Equity, open positions and today's realized PnL of one book, for a risk gate."""
    replay = _replay(_ledger_rows(session, book), day_start=_day_start())
    equity = _risk_equity(replay, _snapshot_index(session), max_age_seconds=max_age_seconds)
    return equity, _open_positions(replay), replay.daily_realized


def day_start() -> datetime:
    """Midnight UTC: where every daily limit starts counting."""
    return _day_start()


def _day_start() -> datetime:
    now = utcnow()
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


# ---------------------------------------------------------------------------
# Market snapshots
# ---------------------------------------------------------------------------


def record_snapshot(session: Session, snapshot: TokenSnapshot) -> MarketSnapshotRow | None:
    """Upsert the latest observation for (chain, token); older events never overwrite.

    A report dated beyond the tolerated skew is rejected (``MARK_TIMESTAMP_FUTURE``) and
    returns ``None``; it never becomes a mark and never suppresses a later correct one.
    """
    return market_snapshots.record_snapshot(session, snapshot)


def _snapshot_index(session: Session) -> dict[tuple[str, str], MarketSnapshotRow]:
    rows = session.scalars(select(MarketSnapshotRow).order_by(MarketSnapshotRow.observed_at)).all()
    return {(row.chain, row.token_address): row for row in rows}


def _source_ref(row: MarketSnapshotRow) -> SourceRef:
    observed = _aware(row.observed_at) or utcnow()
    return SourceRef(name=row.source, url=None, observed_at=observed)


def _mark_freshness(
    mark_usd: Any, source: Any, max_age_seconds: float, now: datetime | None = None
) -> tuple[MarkStatus, int | None]:
    """Typed freshness of one mark and its age in whole seconds.

    The age is null whenever the status is ``unknown``: there is no observation to age, and
    reporting a number there would let a client print a fresh-looking mark that is not one.
    """
    status = _mark_status(mark_usd, source, max_age_seconds, now)
    if status == "unknown" or not isinstance(source, dict):
        return status, None
    observed_raw = source.get("observed_at")
    if not isinstance(observed_raw, str):
        return status, None
    try:
        stamp = _aware(datetime.fromisoformat(observed_raw))
    except ValueError:
        return status, None
    if stamp is None:
        return status, None
    return status, max(int(((now or utcnow()) - stamp).total_seconds()), 0)


def _mark_status(
    mark_usd: Any, source: Any, max_age_seconds: float, now: datetime | None = None
) -> MarkStatus:
    """Typed freshness of one mark, separate from any quote's freshness.

    The classification lives in :func:`ezchain_api.services.pnl.mark_status` so the
    order gate, the account read and the performance/attribution reads cannot drift
    into different verdicts for the same observation.
    """
    observed: datetime | None = None
    if isinstance(source, dict):
        observed_raw = source.get("observed_at")
        if isinstance(observed_raw, str):
            try:
                observed = _aware(datetime.fromisoformat(observed_raw))
            except ValueError:
                observed = None
    return pnl.mark_status(mark_usd, observed, max_age_seconds=max_age_seconds, now=now)


def _mark_can_price(
    snapshot: TokenSnapshot, max_age_seconds: float, now: datetime | None = None
) -> bool:
    """Whether a mark may price at all: positive, sourced and fresh or tolerated future.

    ``stale`` and ``unknown`` are not usable. An exit never asks this to choose its size;
    it only decides whether a *normal* sell can convert its USD notional at the mark.
    """
    if snapshot.price_usd is None or snapshot.price_usd <= 0 or snapshot.source is None:
        return False
    status = _mark_status(snapshot.price_usd, snapshot.source.to_dict(), max_age_seconds, now)
    return status in ("fresh", "future")


# ---------------------------------------------------------------------------
# Read models
# ---------------------------------------------------------------------------


def _position_views(
    replay: Replay,
    snapshots: dict[tuple[str, str], MarketSnapshotRow],
    *,
    max_age_seconds: float = 60.0,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    views: list[dict[str, Any]] = []
    now = now or utcnow()
    for account, (quantity, cost) in replay.positions.items():
        if quantity <= 0:
            continue
        chain, token = _split_position_account(account)
        snapshot = snapshots.get((chain, token))
        mark = snapshot.price_usd if snapshot is not None else None
        # A source describes where a mark came from. A snapshot row can exist with no
        # price (a failed observation); labelling that row with a source would present
        # it as priced and leak an observation age to dashboard/positions/reports.
        source = None if snapshot is None or mark is None else _source_ref(snapshot)
        status, age_seconds = _mark_freshness(
            mark, None if source is None else source.to_dict(), max_age_seconds, now
        )
        # ``unknown`` fails closed: a mark whose freshness cannot be trusted (a legacy
        # far-future observation, an unparsable time) prices nothing. The same holds for
        # ``stale``: an old mark is a label, not a live number. Keeping the price would
        # let equity, composition and unrealized PnL be computed from an old or frozen
        # number while the status said the mark is unusable (CONTRACT I3). The source is
        # not a money number and stays, so the alert feed can still name the source.
        priced = mark is not None and status not in ("stale", "unknown")
        mark_usd = mark if priced else None
        market_value = None if mark_usd is None else quantity * mark_usd
        unrealized = None if market_value is None else market_value - cost
        view = PositionView(
            chain=chain,
            token_address=token,
            symbol=snapshot.symbol if snapshot is not None and snapshot.symbol else token,
            quantity=quantity,
            avg_cost_usd=cost / quantity,
            mark_usd=mark_usd,
            market_value_usd=market_value,
            unrealized_usd=unrealized,
            realized_usd=replay.realized_by_account.get(account, Decimal(0)),
            source=source,
            mark_status=status,
            mark_age_seconds=age_seconds,
            mode="paper",
            name=snapshot.name or None if snapshot is not None else None,
            unrealized_pct=(None if unrealized is None or cost <= 0 else unrealized * 100 / cost),
        )
        views.append(view.to_dict())
    views.sort(key=lambda item: (item["chain"], item["token_address"]))
    return views


def held_tokens(session: Session) -> list[tuple[str, str]]:
    """Every token either book holds: a mark values live positions as well as paper ones."""
    held: dict[tuple[str, str], None] = {}
    for book in BOOKS:
        for account, (quantity, _cost) in _replay(_ledger_rows(session, book)).positions.items():
            if quantity > 0:
                held[_split_position_account(account)] = None
    return list(held)


def positions(session: Session, *, max_age_seconds: float | None = None) -> list[dict[str, Any]]:
    replay = _replay(_ledger_rows(session))
    snapshots = _snapshot_index(session)
    if max_age_seconds is None:
        return _position_views(replay, snapshots)
    return _position_views(replay, snapshots, max_age_seconds=max_age_seconds)


def _risk_equity(
    replay: Replay,
    snapshots: dict[tuple[str, str], MarketSnapshotRow],
    *,
    max_age_seconds: float,
    now: datetime | None = None,
) -> Decimal | None:
    """The equity a risk gate sizes against, or ``None`` when any held mark is unusable.

    The order gate must not disagree with the account read about the same mark: a stale
    or unknown mark prices nothing here either, so it *withholds* the equity instead of
    feeding an old number to percent-of-equity and per-token sizing (CONTRACT I3). The
    incompleteness is information for the caller's entry gates; it never refuses an exit.
    """
    now = now or utcnow()
    equity = replay.cash
    for account, (quantity, _cost) in replay.positions.items():
        if quantity <= 0:
            continue
        chain, token = _split_position_account(account)
        snapshot = snapshots.get((chain, token))
        mark = snapshot.price_usd if snapshot is not None else None
        source = None if snapshot is None or mark is None else _source_ref(snapshot)
        status, _age = _mark_freshness(
            mark, None if source is None else source.to_dict(), max_age_seconds, now
        )
        if mark is None or status in ("stale", "unknown"):
            return None
        equity += quantity * mark
    return equity


def _share_pct(value: Decimal, equity: Decimal) -> str | None:
    """A row's share of equity, computed only when the equity total is usable."""
    if equity <= 0:
        return None
    return str((value * 100 / equity).quantize(SHARE_QUANTUM))


def _chain_mark_status(members: list[dict[str, Any]]) -> str:
    statuses = [str(member.get("mark_status", "unknown")) for member in members]
    if any(status == "unknown" for status in statuses):
        return "unknown"
    if any(status == "future" for status in statuses):
        return "future"
    if any(status == "stale" for status in statuses):
        return "stale"
    return "fresh"


def _composition(
    views: list[dict[str, Any]],
    cash: Decimal,
    *,
    complete: bool,
    equity: Decimal,
    max_age_seconds: float = 60.0,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Per-chain and per-asset composition, computed once on the server.

    An asset without a mark keeps its row with ``market_value_usd`` and ``share_pct`` null:
    it never disappears and is never valued at zero. A chain with any unpriced asset also
    keeps ``market_value_usd`` null, because a partial chain total would be a lie. Cash is
    the settlement asset (USD); its own value is always known, but its share is withheld
    while any open mark is unknown because the denominator (equity) is unknown.

    A chain has no single native quantity: tokens are not fungible across assets, so chain
    rows carry an asset count and a USD total while native quantity lives on the asset row.
    """
    now = now or utcnow()
    assets: list[dict[str, Any]] = []
    for view in views:
        market_value = view["market_value_usd"]
        value = None if market_value is None else Decimal(str(market_value))
        priced = view["mark_usd"] is not None
        assets.append(
            {
                "chain": view["chain"],
                "token_address": view["token_address"],
                "symbol": view["symbol"],
                "kind": "position",
                "quantity": view["quantity"],
                "mark_usd": view["mark_usd"],
                "market_value_usd": market_value,
                "share_pct": (None if not complete or value is None else _share_pct(value, equity)),
                # A source describes where a mark came from. An unmarked row keeps no
                # source: otherwise the UI could show an observation age as if the row
                # were priced (CONTRACT I3).
                "source": view["source"] if priced else None,
                "mark_status": (
                    "unknown"
                    if not priced
                    else _mark_status(view["mark_usd"], view["source"], max_age_seconds, now)
                ),
            }
        )

    chains: list[dict[str, Any]] = []
    for chain in sorted({str(view["chain"]) for view in views}):
        members = [
            asset for asset in assets if asset["kind"] == "position" and asset["chain"] == chain
        ]
        unpriced = sum(1 for asset in members if asset["market_value_usd"] is None)
        total = (
            None
            if unpriced
            else sum((Decimal(str(asset["market_value_usd"])) for asset in members), Decimal(0))
        )
        chains.append(
            {
                "chain": chain,
                "assets": len(members),
                "unpriced_assets": unpriced,
                "market_value_usd": None if total is None else str(total),
                "share_pct": (None if total is None or not complete else _share_pct(total, equity)),
                "mark_status": (
                    "unknown"
                    if unpriced
                    else _chain_mark_status([a for a in assets if a["chain"] == chain])
                ),
            }
        )

    cash_share = _share_pct(cash, equity) if complete else None
    chains.append(
        {
            "chain": SETTLEMENT_CHAIN,
            "assets": 1,
            "unpriced_assets": 0,
            "market_value_usd": str(cash),
            "share_pct": cash_share,
            "mark_status": "fresh",
        }
    )
    assets.append(
        {
            "chain": SETTLEMENT_CHAIN,
            "token_address": None,
            "symbol": SETTLEMENT_ASSET,
            "kind": "cash",
            "quantity": str(cash),
            "mark_usd": "1",
            "market_value_usd": str(cash),
            "share_pct": cash_share,
            "source": None,
            "mark_status": "fresh",
        }
    )
    return chains, assets


def _wallet_composition(
    views: list[dict[str, Any]],
    wallet_rows: list[WalletView],
    replay: Replay,
    *,
    complete: bool,
    equity: Decimal,
) -> list[dict[str, Any]]:
    """Per-wallet contribution to equity: settled cash plus the chain's marked positions.

    A wallet holds cash; the positions its chain holds are the other half of that chain's
    contribution. The settlement wallet owns the unspent genesis cash and no positions.
    The rows add up to equity, so the wallet view is a decomposition of the same total,
    not a second one. An unpriced position on a chain withholds that wallet's
    ``positions_usd`` and ``market_value_usd``, and never values it at zero.

    A position chain with no wallet row, and cash attributed to a wallet id that has no
    row, keep their value in an explicit ``unallocated`` row instead of disappearing from
    the total. The account is still one account; only its attribution is incomplete.
    """
    positions_by_chain: dict[str, list[dict[str, Any]]] = {}
    for view in views:
        positions_by_chain.setdefault(str(view["chain"]), []).append(view)

    rows: list[dict[str, Any]] = []
    # The unallocated bucket in ``wallet_rows`` is a cash read model, not a declared
    # wallet: only declared wallet rows take the per-wallet loop. The bucket's cash is
    # added below with the positions of chains that have no wallet, exactly once.
    declared_wallets = [wallet for wallet in wallet_rows if wallet.id is not None]
    allocated = {wallet.chain for wallet in declared_wallets}
    declared_ids = {wallet.id for wallet in declared_wallets}
    for wallet in declared_wallets:
        members = (
            positions_by_chain.get(wallet.chain, []) if wallet.chain != SETTLEMENT_CHAIN else []
        )
        unpriced = sum(1 for view in members if view["market_value_usd"] is None)
        positions_value = (
            None
            if unpriced
            else sum((Decimal(str(view["market_value_usd"])) for view in members), Decimal(0))
        )
        rows.append(
            _wallet_row(
                wallet_id=wallet.id,
                chain=wallet.chain,
                asset=wallet.asset,
                label=wallet.label,
                settled=wallet.balance_usd,
                positions_value=positions_value,
                unpriced=unpriced,
                complete=complete,
                equity=equity,
            )
        )

    unallocated = sorted(chain for chain in positions_by_chain if chain not in allocated)
    unattributed_cash = sum(
        (
            balance
            for wallet_id, balance in replay.wallet_cash.items()
            if wallet_id not in declared_ids
        ),
        Decimal(0),
    )
    if unallocated or unattributed_cash != 0:
        members = [view for chain in unallocated for view in positions_by_chain[chain]]
        unpriced = sum(1 for view in members if view["market_value_usd"] is None)
        positions_value = (
            None
            if unpriced
            else sum((Decimal(str(view["market_value_usd"])) for view in members), Decimal(0))
        )
        rows.append(
            _wallet_row(
                wallet_id=None,
                chain="unallocated",
                asset=SETTLEMENT_ASSET,
                label="Unallocated paper cash and positions",
                settled=unattributed_cash,
                positions_value=positions_value,
                unpriced=unpriced,
                complete=complete,
                equity=equity,
            )
        )
    return rows


def _wallet_row(
    *,
    wallet_id: str | None,
    chain: str,
    asset: str,
    label: str,
    settled: Decimal,
    positions_value: Decimal | None,
    unpriced: int,
    complete: bool,
    equity: Decimal,
) -> dict[str, Any]:
    market_value = None if positions_value is None else settled + positions_value
    return {
        "wallet_id": wallet_id,
        "chain": chain,
        "asset": asset,
        "label": label,
        "settled_usd": str(settled),
        "positions_usd": None if positions_value is None else str(positions_value),
        "market_value_usd": None if market_value is None else str(market_value),
        "share_pct": (
            None if market_value is None or not complete else _share_pct(market_value, equity)
        ),
        "mark_status": "unknown" if unpriced else "known",
    }


def account_snapshot(session: Session, *, book: str = BOOK_PAPER) -> dict[str, Any]:
    """Cash, realized, unrealized, equity and composition projected from the ledger.

    A read model never writes: genesis and the wallet declarations are bootstrapped at
    boot and on order placement, so this function can report a deleted wallet row as
    missing instead of healing the state it is meant to expose. Marks come from the
    latest market snapshot. A position without a mark reports ``mark_usd = null`` and
    makes the account incomplete: ``equity_usd`` and ``unrealized_usd`` are withheld
    (CONTRACT I3), while ``known_market_value_usd`` names the partial sum explicitly.
    ``by_asset``, ``by_chain`` and ``by_wallet`` are always server-computed; their shares
    are null while the total is unknown.

    ``wallets`` reports each wallet's identity and its settled cash and adds the
    ``unallocated`` bucket, and ``by_wallet`` decomposes the same equity into settled
    cash plus the marked positions of that wallet's chain. Both are projections of the
    ledger, never stored balances. One call reads one book, so the two are never summed.
    """
    now = utcnow()
    max_age = get_settings().max_mark_age_seconds
    replay = _replay(_ledger_rows(session, book))
    views = _position_views(replay, _snapshot_index(session), max_age_seconds=max_age, now=now)
    known_market_value = Decimal(0)
    unrealized = Decimal(0)
    unpriced: list[dict[str, Any]] = []
    for view in views:
        market_value = view["market_value_usd"]
        if market_value is None:
            unpriced.append(
                {
                    "chain": view["chain"],
                    "token_address": view["token_address"],
                    "symbol": view["symbol"],
                    "quantity": view["quantity"],
                }
            )
            continue
        known_market_value += Decimal(str(market_value))
        unrealized += Decimal(str(view["unrealized_usd"]))
    complete = not unpriced
    equity = replay.cash + known_market_value
    max_age = get_settings().max_mark_age_seconds
    now = utcnow()
    by_chain, by_asset = _composition(
        views,
        replay.cash,
        complete=complete,
        equity=equity,
        max_age_seconds=max_age,
        now=now,
    )
    wallet_rows = wallet_views(session, replay)
    by_wallet = _wallet_composition(views, wallet_rows, replay, complete=complete, equity=equity)
    return {
        "cash_usd": str(replay.cash),
        "equity_usd": str(equity) if complete else None,
        "realized_usd": str(replay.realized),
        "unrealized_usd": str(unrealized) if complete else None,
        "complete": complete,
        "marks_unknown": not complete,
        "known_market_value_usd": str(known_market_value),
        "unpriced_positions": unpriced,
        "by_chain": by_chain,
        "by_asset": by_asset,
        "wallets": [view.to_dict() for view in wallet_rows],
        "by_wallet": by_wallet,
        "positions": [{**view, "mode": book} for view in views],
        "mode": book,
    }


def daily_realized_pnl(session: Session) -> Decimal:
    """Net realized PnL booked since UTC midnight, from the ledger only."""
    return _replay(_ledger_rows(session), day_start=_day_start()).daily_realized


def orders(session: Session, limit: int = 50, offset: int = 0) -> list[PaperOrderRow]:
    """Newest-first order history. ``offset`` pages past the newest ``limit`` rows.

    ``id`` breaks a ``created_at`` tie so consecutive pages never overlap or skip a row
    when two orders share a timestamp.
    """
    return list(
        session.scalars(
            select(PaperOrderRow)
            .order_by(PaperOrderRow.created_at.desc(), PaperOrderRow.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )


def fills(session: Session, limit: int = 50, offset: int = 0) -> list[PaperFillRow]:
    """Newest-first fill history; ``offset`` pages past the newest ``limit`` rows."""
    return list(
        session.scalars(
            select(PaperFillRow)
            .order_by(PaperFillRow.created_at.desc(), PaperFillRow.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )


# ---------------------------------------------------------------------------
# Order service
# ---------------------------------------------------------------------------


class ProfileLoosensStrategy(ValueError):
    """A per-order profile asks for more risk than the strategy that placed the order."""

    def __init__(self, requested: str | None, pinned: str) -> None:
        super().__init__(f"order profile {requested!r} loosens the strategy's {pinned!r}")
        self.requested = requested
        self.pinned = pinned


def resolve_profile_name(
    session: Session,
    *,
    strategy_id: str | None,
    requested: str | None,
    side: str,
    settings: Settings,
) -> str | None:
    """Resolve a profile name from its three inputs, before an order amount exists.

    The order gate calls this through :func:`resolve_order_profile`; the sizing resolver at
    the API edge calls it too, so the name used to size a ticket is the same one that gate
    will enforce. An unknown name raises ``PROFILE_UNKNOWN`` and never falls back.
    """
    if requested is not None and requested not in TRADE_RISK_PROFILES:
        raise ValueError("PROFILE_UNKNOWN")
    pinned: str | None = None
    if strategy_id is not None:
        strategy = session.get(StrategyRow, strategy_id)
        if strategy is not None:
            pinned = strategy.risk_profile
    if pinned is not None and pinned not in TRADE_RISK_PROFILES:
        raise ValueError("PROFILE_UNKNOWN")
    if pinned is None:
        return requested if requested is not None else settings.trade_risk_profile
    if requested is None:
        return pinned
    if PROFILE_RANK.get(requested, 0) > PROFILE_RANK.get(pinned, 0):
        if side == "buy":
            raise ProfileLoosensStrategy(requested, pinned)
        return pinned
    return requested


def resolve_order_profile(
    session: Session,
    payload: OrderRequest,
    settings: Settings,
) -> str | None:
    """The one profile that shapes this order, resolved once from the strategy row.

    Precedence, and nothing else: a strategy's own profile is the floor on risk for its
    orders, a per-order request may only *tighten* it, and the deployment profile
    (``settings.trade_risk_profile``) is the default when neither names one.

    So for an order that names a strategy with a profile:

    * no request profile — the strategy's profile applies (never the deployment default);
    * the same or a tighter profile — that tighter profile applies;
    * a looser profile — refused with ``PROFILE_LOOSENS_STRATEGY`` for an entry. A sell is
      exempt because the floor is an entry gate: an exit may not be trapped by it.

    A strategy with no profile inherits the deployment default exactly as before, and so
    does an order naming a ``strategy_id`` whose row no longer exists. An unknown name,
    requested or pinned, raises ``PROFILE_UNKNOWN`` and never falls back silently.
    """
    return resolve_profile_name(
        session,
        strategy_id=payload.strategy_id,
        requested=payload.risk_profile,
        side=payload.side,
        settings=settings,
    )


def trade_profile_from_settings(
    settings: Settings, requested: str | None = None
) -> TradeRiskProfile | None:
    """The profile that shapes one order.

    ``requested`` is the already-resolved name from :func:`resolve_order_profile`, so the
    strategy row's bound has been applied before this point. The deployment profile is
    only the default when that resolution names none. An unknown name stays a typed
    rejection and never falls back silently.
    """
    name = requested if requested is not None else settings.trade_risk_profile
    if name is None:
        return None
    profile = TRADE_RISK_PROFILES.get(name)
    if profile is None:
        raise ValueError("PROFILE_UNKNOWN")
    return profile


def freshness_from_settings(settings: Settings) -> FreshnessPolicy:
    """One freshness policy per process, built from the per-class settings budgets.

    The mark gate, the quote gate and the alert tracker all read the same instance, so a
    mark the order gate calls stale is exactly the mark the router refuses to price.
    """
    return FreshnessPolicy(
        max_age_by_class={
            "mark": float(settings.max_mark_age_seconds),
            "quote": float(settings.max_quote_age_seconds),
            "candle": float(settings.max_candle_age_seconds),
            "feed": float(settings.max_feed_age_seconds),
        }
    )


def effective_max_order_usd(settings: Settings, profile: TradeRiskProfile | None) -> Decimal:
    """The one absolute order ceiling enforced for this order.

    A profile the owner chose owns its own bound: ``high`` means $250, the number the
    profile defines, so an order above it is refused. The deployment's ``max_order_usd``
    is only the fallback used when no profile shapes the order — it is never a cross-cap
    that silently widens (or narrows) a profile's bound. Enforcement and the
    ``/paper/limits`` read model both call this function, so the displayed limit cannot
    diverge from the one the gate applies.
    """
    if profile is not None:
        return profile.max_order_usd
    return settings.max_order_usd


def limits_from_settings(settings: Settings, requested: str | None = None) -> RiskLimits:
    """The limits enforced for one order, with the profile the owner chose.

    ``requested`` selects the profile for this order; the deployment profile is the
    default. A profile shapes the trade (minimum size, its own maximum, percent of
    equity, per-token cap, slippage). With no profile at all the deployment's settings
    are the whole policy.
    """
    profile = trade_profile_from_settings(settings, requested)
    if profile is None:
        return RiskLimits(
            max_order_usd=settings.max_order_usd,
            max_position_usd=settings.max_position_usd,
            max_open_positions=settings.max_open_positions,
            max_daily_loss_usd=settings.max_daily_loss_usd,
            max_quote_age_seconds=float(settings.max_quote_age_seconds),
            max_mark_age_seconds=float(settings.max_mark_age_seconds),
            min_pair_age_minutes=settings.min_pair_age_minutes,
            min_liquidity_usd=settings.min_liquidity_usd,
            paper_mark_max_order_usd=settings.paper_mark_max_order_usd,
            max_price_impact_pct=settings.max_price_impact_pct,
            max_concentration_pct=settings.max_concentration_pct,
            max_single_asset_pct=settings.max_single_asset_pct,
            max_priority_fee_usd=settings.max_priority_fee_usd,
            new_token_min_age_minutes=settings.new_token_min_age_minutes,
            new_token_min_liquidity_usd=settings.new_token_min_liquidity_usd,
            require_stop=settings.require_stop,
            allowed_hours=settings.allowed_hours,
        )
    return RiskLimits(
        min_order_usd=profile.min_order_usd,
        max_order_usd=effective_max_order_usd(settings, profile),
        max_order_pct_of_equity=profile.max_order_pct_of_equity,
        per_token_cap_usd=profile.per_token_cap_usd,
        max_slippage_bps=profile.max_slippage_bps,
        max_position_usd=settings.max_position_usd,
        max_open_positions=settings.max_open_positions,
        max_daily_loss_usd=settings.max_daily_loss_usd,
        max_quote_age_seconds=float(settings.max_quote_age_seconds),
        max_mark_age_seconds=float(settings.max_mark_age_seconds),
        min_pair_age_minutes=settings.min_pair_age_minutes,
        min_liquidity_usd=settings.min_liquidity_usd,
        paper_mark_max_order_usd=settings.paper_mark_max_order_usd,
        max_price_impact_pct=settings.max_price_impact_pct,
        max_concentration_pct=settings.max_concentration_pct,
        max_single_asset_pct=settings.max_single_asset_pct,
        max_priority_fee_usd=settings.max_priority_fee_usd,
        new_token_min_age_minutes=settings.new_token_min_age_minutes,
        new_token_min_liquidity_usd=settings.new_token_min_liquidity_usd,
        require_stop=settings.require_stop,
        allowed_hours=settings.allowed_hours,
    )


def policy_evidence(
    settings: Settings,
    profile_name: str | None,
    amount_usd: Decimal,
    strategy_id: str | None,
) -> dict[str, Any]:
    """The sizing decision persisted on an order: amount, profile, limits and source."""
    # The document carries the five sizing fields enforcement applied, read from the
    # limits the order was actually measured against — not recomputed from the profile, so
    # a deployment override cannot make the record disagree with the decision.
    enforced = limits_from_settings(settings, profile_name)
    return {
        "resolved_amount_usd": str(amount_usd),
        "profile": profile_name,
        "limits": trade_policy.limits_snapshot(
            PolicyLimits(
                min_order_usd=enforced.min_order_usd,
                max_order_usd=enforced.max_order_usd,
                max_order_pct_of_equity=enforced.max_order_pct_of_equity,
                per_token_cap_usd=enforced.per_token_cap_usd,
                max_slippage_bps=enforced.max_slippage_bps,
            )
        ),
        "source": "strategy" if strategy_id is not None else "manual",
    }


def _fill_fee(notional: Decimal, quote: Quote, settings: Settings) -> Decimal:
    """The fill's fee: the larger of the paper fee and the quote's own cost.

    A ``paper_mark`` carries no venue cost, so the platform's flat paper fee is the whole
    fee. An executable quote already pays a pool/aggregator fee and gas, reported as
    ``quote.fee_usd``: charging the bps fee *on top* would bill the same liquidity twice,
    and charging only the bps fee would hide a 0.25% LI.FI fee or three dollars of gas.
    The maximum of the two is never less than either honest number and never their sum.

    The value is ``preview_cost``'s fill fee: the cost sheet previewed before the
    click and this journaled fee are one formula by construction, never two.
    """
    return _preview_cost(notional, quote, settings).fill_fee_usd


def _preview_cost(notional: Decimal, quote: Quote, settings: Settings) -> CostPreview:
    """The full cost sheet for one quote at one notional, via the shared model."""
    return preview_cost(
        kind=quote.kind,
        notional_usd=notional,
        venue_fee_usd=quote.fee_usd,
        network_fee_usd=quote.network_fee_usd,
        price_impact_pct=quote.price_impact_pct,
        amount_out=quote.amount_out,
        fee_bps=settings.paper_fee_bps,
        source=quote.source,
    )


def _record(
    quote: Quote, notional: Decimal, settings: Settings, *, reduce_only: bool = False
) -> dict[str, Any]:
    """The persisted intent record: the quote plus its pre-trade cost preview.

    Every order that reached a quote records this before it fires (or is rejected),
    so the recorded preview belongs to the intent, never to a strategy: automated and
    manual orders share this path, and the preview is replayable from the order row.
    A reduce-only exit also records the flag, so the entry-gate exemption that was
    applied to this decision is visible on the order it produced.
    """
    record = quote.to_dict()
    record["cost_preview"] = _preview_cost(notional, quote, settings).to_dict()
    if reduce_only:
        record["reduce_only"] = True
    return record


class OrderNotFound(Exception):
    """Raised when a cancel names an order that does not exist."""

    code = "ORDER_NOT_FOUND"

    def __init__(self, order_id: str) -> None:
        self.order_id = order_id
        super().__init__(f"order {order_id} not found")


class OrderNotCancellable(Exception):
    """Raised when a cancel names an order whose status is already final."""

    code = "ORDER_NOT_CANCELLABLE"

    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(f"a {status} order cannot be cancelled")


class IdempotencyConflict(Exception):
    """Raised when an idempotency key is reused with a different request payload.

    The key names a single order: replaying it with the same payload returns the
    original order, but a changed payload must surface as ``409
    IDEMPOTENCY_CONFLICT`` instead of silently succeeding.
    """

    code = "IDEMPOTENCY_CONFLICT"

    def __init__(self, idempotency_key: str) -> None:
        self.idempotency_key = idempotency_key
        super().__init__("idempotency key was already used for a different order payload")


# Every field that gives the key its meaning. Adding a payload field without adding it
# here would let one key name two different orders, so the schema-drift test in
# tests/paper/test_orders.py fails until the new field is covered. Rows written before
# the fingerprint column have no stored hash; their values are read from the persisted
# order, so a new field also needs a column and a backfill at that point.
_FINGERPRINT_FIELDS = (
    "chain",
    "token_address",
    "side",
    "amount_usd",
    "strategy_id",
    "quantity",
    "reduce_only",
    "risk_profile",
    # Added with the server-sized exits; None values are omitted, so an existing
    # payload's hash does not move.
    "sell_percent",
    "sell_initials",
    # Entry protection. The ladder is canonicalized before hashing: it is a tuple of
    # frozen dataclasses, and an empty default is omitted like any other absent value.
    "stop_loss_pct",
    "take_profit_pct",
    "take_profit_levels",
    "trailing_pct",
    "limit_price",
    "strategy_version",
)
# Fields added after the fingerprint column existed have no stored order column. A row
# written before them is replayed with the value it could have had: no exact quantity and
# not a reduce-only exit. A request that supplies either value therefore conflicts with a
# legacy row instead of replaying a different intent.
_LEGACY_FINGERPRINT_DEFAULTS = {
    "quantity": None,
    "reduce_only": False,
    "risk_profile": None,
    "strategy_version": None,
}


def _canonical_decimal(value: Decimal) -> str:
    """One spelling per value, so ``50``, ``50.0`` and ``50.00`` hash alike."""
    if not value.is_finite():
        raise ValueError("a fingerprint cannot be built from a non-finite decimal")
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _fingerprint(values: dict[str, Any]) -> str:
    """SHA-256 of a payload's canonical JSON: sorted keys, no whitespace, exact money.

    ``None`` fields are omitted rather than encoded as ``null``, so an optional field
    that a caller does not supply hashes the same as one added later with a ``None``
    default. A supplied value still changes the hash.
    """
    canonical = {
        name: _canonical_decimal(value) if isinstance(value, Decimal) else value
        for name, value in values.items()
        if value is not None
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _request_fingerprint(payload: OrderRequest) -> str:
    """Canonical hash of the request payload the idempotency key is bound to."""
    values = {name: getattr(payload, name) for name in _FINGERPRINT_FIELDS}
    # ``sell_initials`` defaults to False rather than None, so encoding it would move
    # every existing key's hash. Absent and False are the same intent; True still hashes.
    if values.get("sell_initials") is False:
        values.pop("sell_initials")
    levels = values.get("take_profit_levels")
    if levels:
        values["take_profit_levels"] = [
            {
                "gain_pct": _canonical_decimal(level.gain_pct),
                "fraction": (
                    None if level.fraction is None else _canonical_decimal(level.fraction)
                ),
            }
            for level in levels
        ]
    else:
        values.pop("take_profit_levels", None)
    return _fingerprint(values)


def _stored_fingerprint(order: PaperOrderRow) -> str:
    """The fingerprint of the order as persisted, for rows written before 0011."""
    return _fingerprint(
        {
            name: getattr(order, name, _LEGACY_FINGERPRINT_DEFAULTS.get(name))
            for name in _FINGERPRINT_FIELDS
        }
    )


def _find_order(session: Session, idempotency_key: str) -> PaperOrderRow | None:
    return session.scalar(
        select(PaperOrderRow).where(PaperOrderRow.idempotency_key == idempotency_key)
    )


def _replay_existing(
    session: Session, payload: OrderRequest, existing: PaperOrderRow
) -> PaperOrderRow:
    """Return the original order, proving the key names this exact payload.

    A row written before the fingerprint column has no stored hash. Derive it from
    the persisted order so an identical retry still replays while a changed payload
    is refused, then persist the derived hash so the row is checked directly next
    time. A row whose stored values were rounded by the database will not match a
    finer request amount: that is a conflict, never a silent replay.
    """
    expected = existing.request_fingerprint
    actual = _request_fingerprint(payload)
    if expected is None:
        expected = _stored_fingerprint(existing)
        if expected != actual:
            raise IdempotencyConflict(payload.idempotency_key)
        if not session.is_active:
            # A failed flush earlier in the request leaves the session unusable; the
            # replay is still valid, so start a clean transaction for the backfill.
            session.rollback()
        existing.request_fingerprint = actual
        # The replay path has no other writes; commit the backfill so it survives a
        # rolled-back or closed request session.
        session.commit()
    elif expected != actual:
        raise IdempotencyConflict(payload.idempotency_key)
    _ORDER_CREATED.set(False)
    return existing


def _claim_order(
    session: Session, payload: OrderRequest, actor: OrderActor
) -> PaperOrderRow | None:
    """Insert the order row to claim the idempotency key. None means another won."""
    order = PaperOrderRow(
        id=new_id(),
        idempotency_key=payload.idempotency_key,
        request_fingerprint=_request_fingerprint(payload),
        chain=payload.chain,
        token_address=payload.token_address,
        side=payload.side,
        amount_usd=payload.amount_usd,
        status="pending",
        strategy_id=payload.strategy_id,
        actor_kind=actor.kind,
        actor_id=actor.id,
        created_at=utcnow(),
    )
    session.add(order)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return None
    return order


def _resume_claimed(
    session: Session, payload: OrderRequest, order: PaperOrderRow
) -> PaperOrderRow | None:
    """Continue the order an approval stored, instead of claiming a second one.

    The row was claimed when the agent proposed the order and is what the person approved,
    so its id and idempotency key stay. It enters the fill window only while it still
    waits (``pending`` for a retry or the background completion, ``pending_approval`` for
    the approval that just claimed its decision): one conditional UPDATE is the claim, so
    a retry that races the completion (or reads a stale row from its identity map) cannot
    re-enter an order that already filled. ``None`` means the row moved on and the caller
    must replay it as is.
    """
    updated = cast(
        CursorResult[Any],
        session.execute(
            update(PaperOrderRow)
            .where(
                PaperOrderRow.id == order.id,
                # ``open`` is a resting limit order the matcher resumes; the conditional
                # UPDATE is still the one claim, so a cancel or a second pass cannot re-enter it.
                PaperOrderRow.status.in_(("pending", "pending_approval", "open")),
            )
            .values(status="pending", reason=None, reasons=None)
        ),
    )
    session.expire(order)
    if cast(Any, updated).rowcount != 1:
        return None
    session.refresh(order)
    _RESUMING.set(None)
    _ORDER_CREATED.set(False)
    return order


def _claim_or_existing(
    session: Session, payload: OrderRequest, actor: OrderActor
) -> tuple[PaperOrderRow, bool]:
    """Return (order, created). ``created`` is False when the key already existed."""
    resuming = _RESUMING.get()
    if resuming is not None and resuming.idempotency_key == payload.idempotency_key:
        resumed = _resume_claimed(session, payload, resuming)
        if resumed is not None:
            return resumed, True
        existing = _find_order(session, payload.idempotency_key)
        if existing is None:  # pragma: no cover - the unique index guarantees a row exists
            raise RuntimeError("idempotency claim lost without an existing order")
        return _replay_existing(session, payload, existing), False
    order = _claim_order(session, payload, actor)
    if order is not None:
        _ORDER_CREATED.set(True)
        return order, True
    existing = _find_order(session, payload.idempotency_key)
    if existing is None:  # pragma: no cover - the unique index guarantees a row exists
        raise RuntimeError("idempotency claim lost without an existing order")
    return _replay_existing(session, payload, existing), False


def claim_pending(
    session: Session, payload: OrderRequest, actor: OrderActor
) -> tuple[PaperOrderRow, bool]:
    """Claim the idempotency key as a durable pending order before the slow work.

    The row exists before the quote, so a response budget that expires still leaves
    something for the client to poll and for a retry to resume. ``created`` is False
    when the key already named an order; a changed payload under the same key is still
    an ``IdempotencyConflict``.
    """
    order = _claim_order(session, payload, actor)
    if order is not None:
        session.commit()
        session.refresh(order)
        _ORDER_CREATED.set(True)
        return order, True
    existing = _find_order(session, payload.idempotency_key)
    if existing is None:  # pragma: no cover - the unique index guarantees a row exists
        raise RuntimeError("idempotency claim lost without an existing order")
    return _replay_existing(session, payload, existing), False


def mark_quote_timeout(session: Session, order_id: str) -> PaperOrderRow | None:
    """Name the timeout on a still-pending order and return the stored row.

    The response budget expiring is not a refusal: the venue may still answer, so the
    row stays pending for the background completion and a retry. The write lives in the
    service with the rest of the order lifecycle; a conditional UPDATE means a row that
    finished in the meantime keeps its real outcome. ``None`` means the row is gone.
    """
    session.execute(
        update(PaperOrderRow)
        .where(PaperOrderRow.id == order_id, PaperOrderRow.status == "pending")
        .values(
            reason="QUOTE_TIMEOUT",
            reasons=[
                {
                    "code": "QUOTE_TIMEOUT",
                    "message": message_for("QUOTE_TIMEOUT"),
                    "detail": None,
                }
            ],
        )
    )
    session.commit()
    return session.get(PaperOrderRow, order_id, populate_existing=True)


async def complete_pending(
    new_session: Callable[[], Session],
    order_id: str,
    payload: OrderRequest,
    settings: Settings,
    dexscreener: DexScreenerClient,
    quotes: QuoteRouter,
    actor: OrderActor,
) -> None:
    """Finish a pending order on the server after its response budget expired.

    Runs on its own session so the response can close while the venue still answers.
    A row that is no longer pending is left alone: the fill (or refusal) it already
    has is the answer, and a second attempt would be a second order.
    """
    with new_session() as session:
        row = await on_worker(session.get, PaperOrderRow, order_id)
        if row is None or row.status != "pending":
            return
        try:
            await place_order(
                session,
                payload,
                settings,
                dexscreener,
                quotes,
                actor=actor,
                resume_order=row,
            )
        except Exception:  # noqa: BLE001 - the next retry resumes the same row
            await on_worker(session.rollback)
            logger.exception("pending order %s did not complete", order_id)


def _structured_reasons(value: Any) -> list[dict[str, Any]]:
    """Normalize a reason code, string or RiskReason into the persisted shape."""
    if isinstance(value, str):
        items = [part for part in value.split(",") if part]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = [value]
    out: list[dict[str, Any]] = []
    for item in items:
        if hasattr(item, "to_dict"):
            out.append(item.to_dict())
        else:
            code = str(item)
            out.append(
                {
                    "code": code,
                    "message": message_for(code),
                    "detail": None,
                }
            )
    return out


def _reject_new(
    session: Session,
    payload: OrderRequest,
    reason: str,
    snapshot: TokenSnapshot | None = None,
    quote_json: dict[str, Any] | None = None,
    reasons: Any = None,
    *,
    actor: OrderActor = UNKNOWN_ACTOR,
    policy_json: dict[str, Any] | None = None,
) -> PaperOrderRow:
    """Persist a rejection before a quote exists (insufficient position, no exit route)."""
    order, created = _claim_or_existing(session, payload, actor)
    if not created:
        return order
    if snapshot is not None:
        record_snapshot(session, snapshot)
    order.status = "rejected"
    order.reason = reason
    order.reasons = _structured_reasons(reasons if reasons is not None else reason)
    order.quote_json = quote_json
    order.policy_json = policy_json
    session.commit()
    return order


def _reject_after_quote(
    session: Session,
    payload: OrderRequest,
    reason: str,
    *,
    snapshot: TokenSnapshot,
    quote: Quote,
    settings: Settings,
    reduce_only: bool = False,
    reasons: Any = None,
    actor: OrderActor = UNKNOWN_ACTOR,
) -> PaperOrderRow:
    """Persist a rejection that has a quote, so the refused size stays replayable.

    The recorded preview is this order's (the intent's), never a strategy's: the order
    row carries the quote and the cost sheet computed before the refusal.
    """
    order, created = _claim_or_existing(session, payload, actor)
    if not created:
        return order
    record_snapshot(session, snapshot)
    order.status = "rejected"
    order.reason = reason
    order.reasons = _structured_reasons(reasons if reasons is not None else reason)
    order.quote_kind = quote.kind
    notional = quote.amount_in if payload.side == "buy" else quote.amount_out
    order.quote_json = _record(quote, notional, settings, reduce_only=reduce_only)
    session.commit()
    return order


def _mark_rejected(
    session: Session, order: PaperOrderRow, reason: str, reasons: Any = None
) -> PaperOrderRow:
    order.status = "rejected"
    order.reason = reason
    order.reasons = _structured_reasons(reasons if reasons is not None else reason)
    session.commit()
    return order


def _attach_quote_price(snapshot: TokenSnapshot, quote: Quote) -> TokenSnapshot:
    """Use the executable quote price when the market feed has no price for the token."""
    if snapshot.price_usd is not None or quote.price <= 0:
        return snapshot
    return replace(snapshot, price_usd=quote.price, source=quote.source)


MAX_TAKE_PROFIT_LEVELS = 3


def _take_profit_ladder(
    levels: tuple[Any, ...],
) -> list[dict[str, str]]:
    """The ladder params for one take-profit arm, equal-split when fractions are blank."""
    count = len(levels)
    if count > MAX_TAKE_PROFIT_LEVELS:
        raise ProtectionValidationError(
            "PROTECTION_PARAM_RANGE",
            f"take_profit_levels accepts at most {MAX_TAKE_PROFIT_LEVELS} targets",
        )
    named = [level.fraction for level in levels]
    if all(fraction is None for fraction in named):
        share = (Decimal(1) / Decimal(count)).quantize(Decimal("0.00000001"))
        fractions = [share] * count
        fractions[-1] = Decimal(1) - share * (count - 1)
    elif all(fraction is not None for fraction in named):
        fractions = [cast(Decimal, fraction) for fraction in named]
    else:
        raise ProtectionValidationError(
            "PROTECTION_PARAM_MISSING",
            "take_profit_levels must name every fraction or leave every fraction blank",
        )
    return [
        {"gain_pct": str(level.gain_pct), "fraction": str(fraction)}
        for level, fraction in zip(levels, fractions, strict=True)
    ]


def _entry_protection(payload: OrderRequest) -> list[tuple[str, dict[str, Any]]]:
    """The protection arms a buy asks the server to create, in firing order.

    Take profit is either one rung or a ladder of up to three targets; a ladder is
    one arm whose levels fire in turn, so the position's protection is one row.
    """
    specs: list[tuple[str, dict[str, Any]]] = []
    if payload.stop_loss_pct is not None:
        specs.append(("stop_loss", {"loss_pct": str(payload.stop_loss_pct)}))
    if payload.take_profit_levels:
        if payload.take_profit_pct is not None:
            raise ProtectionValidationError(
                "PROTECTION_CONFLICT",
                "name take_profit_pct or take_profit_levels, not both",
            )
        specs.append(("take_profit", {"levels": _take_profit_ladder(payload.take_profit_levels)}))
    elif payload.take_profit_pct is not None:
        specs.append(("take_profit", {"gain_pct": str(payload.take_profit_pct)}))
    if payload.trailing_pct is not None:
        specs.append(("trailing_stop", {"trailing_pct": str(payload.trailing_pct)}))
    return specs


def _sell_quantity(
    payload: OrderRequest,
    snapshot: TokenSnapshot,
    held_qty: Decimal,
    held_cost: Decimal,
    *,
    mark_usable: bool,
) -> Decimal | None:
    """The token quantity to quote for a sell, never more than is held.

    Quantity comes first: a caller that knows the position (a protection arm, a
    position screen) sends the token amount, so the exit is exact even when no mark is
    available. Without one, a normal sell converts its USD notional at the market mark
    and fails closed (``None``) without a usable mark. A reduce-only exit with no
    quantity asks for the whole position: the exit sizes from the *held quantity*, never
    from the mark, and its executable route is the price. A stale mark therefore cannot
    trap a position by deciding how much of it to leave behind.
    """
    exit_only = payload.reduce_only or payload.sell_percent is not None or payload.sell_initials
    if payload.quantity is not None:
        return min(payload.quantity, held_qty)
    sell_percent = payload.sell_percent
    if sell_percent is not None:
        pct = sell_percent / Decimal(100)
        if pct >= 1:
            # A full exit is exactly the held quantity: rounding a dust position at the
            # ledger scale must never turn it into zero and refuse the exit.
            return held_qty
        return min((held_qty * pct).quantize(QUANTITY_QUANTUM, rounding=ROUND_DOWN), held_qty)
    if payload.sell_initials:
        # Sell the initial cost basis back, keeping any profit in the position.
        if (
            held_cost <= 0
            or not mark_usable
            or snapshot.price_usd is None
            or snapshot.price_usd <= 0
        ):
            return held_qty if exit_only else None
        qty = held_cost / snapshot.price_usd
        return min(qty, held_qty)
    if not mark_usable:
        return held_qty if exit_only else None
    mark = snapshot.price_usd
    assert mark is not None
    return min(payload.amount_usd / mark, held_qty)


_LIMIT_INTENT_FIELDS = (
    "chain",
    "token_address",
    "side",
    "amount_usd",
    "idempotency_key",
    "strategy_id",
    "quantity",
    "reduce_only",
    "sell_percent",
    "sell_initials",
    "risk_profile",
    "limit_price",
    "stop_loss_pct",
    "take_profit_pct",
    "trailing_pct",
)


def _limit_intent(payload: OrderRequest) -> dict[str, Any]:
    """The resting order's own request, stored so a later pass resumes exactly it."""
    stored: dict[str, Any] = {}
    for name in _LIMIT_INTENT_FIELDS:
        value = getattr(payload, name, None)
        stored[name] = None if value is None else str(value)
    stored["reduce_only"] = bool(payload.reduce_only)
    stored["sell_initials"] = bool(payload.sell_initials)
    # The ladder is a tuple of frozen targets, so it is stored as plain JSON objects.
    stored["take_profit_levels"] = [
        {
            "gain_pct": str(level.gain_pct),
            "fraction": None if level.fraction is None else str(level.fraction),
        }
        for level in payload.take_profit_levels
    ]
    return stored


def _limit_intent_from_row(row: PaperOrderRow) -> OrderRequest | None:
    """Rebuild a resting order's request, or None when its stored intent is unusable."""
    value = (row.quote_json or {}).get("limit")
    stored = value.get("intent") if isinstance(value, dict) else None
    if not isinstance(stored, dict):
        return None
    try:
        levels = stored.get("take_profit_levels", [])
        if not isinstance(levels, list):
            raise ValueError("take_profit_levels is not a list")
        return OrderRequest(
            chain=str(stored["chain"]),
            token_address=str(stored["token_address"]),
            side=str(stored["side"]),  # type: ignore[arg-type]
            amount_usd=Decimal(str(stored["amount_usd"])),
            idempotency_key=str(stored["idempotency_key"]),
            strategy_id=(None if stored.get("strategy_id") is None else str(stored["strategy_id"])),
            quantity=(None if stored.get("quantity") is None else Decimal(str(stored["quantity"]))),
            reduce_only=bool(stored.get("reduce_only")),
            sell_percent=(
                None if stored.get("sell_percent") is None else Decimal(str(stored["sell_percent"]))
            ),
            sell_initials=bool(stored.get("sell_initials")),
            risk_profile=(
                None if stored.get("risk_profile") is None else str(stored["risk_profile"])
            ),
            limit_price=(
                None if stored.get("limit_price") is None else Decimal(str(stored["limit_price"]))
            ),
            stop_loss_pct=(
                None
                if stored.get("stop_loss_pct") is None
                else Decimal(str(stored["stop_loss_pct"]))
            ),
            take_profit_pct=(
                None
                if stored.get("take_profit_pct") is None
                else Decimal(str(stored["take_profit_pct"]))
            ),
            take_profit_levels=tuple(
                TakeProfitTarget(
                    gain_pct=Decimal(str(level["gain_pct"])),
                    fraction=(
                        None if level.get("fraction") is None else Decimal(str(level["fraction"]))
                    ),
                )
                for level in levels
            ),
            trailing_pct=(
                None if stored.get("trailing_pct") is None else Decimal(str(stored["trailing_pct"]))
            ),
        )
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None


def _limit_crossed(side: str, price: Decimal, limit_price: Decimal) -> bool:
    """A buy is executable at or below its limit; a sell at or above it."""
    return price <= limit_price if side == "buy" else price >= limit_price


def _park_limit_order(
    session: Session,
    order: PaperOrderRow,
    payload: OrderRequest,
    quote: Quote,
    *,
    exit_only: bool,
) -> PaperOrderRow:
    """Keep a validated limit order open instead of filling it away from its price."""
    order.status = "open"
    order.reason = None
    order.reasons = None
    order.quote_kind = quote.kind
    order.quote_json = {
        "limit": {"price": str(payload.limit_price), "intent": _limit_intent(payload)},
        "quote": quote.to_dict(),
        "reduce_only": exit_only,
    }
    session.commit()
    return order


def _settle_limit_fill(
    session: Session, order: PaperOrderRow, intent: OrderRequest
) -> PaperOrderRow:
    """Record a fill that could not satisfy the whole order as partially filled.

    This account writes one fill per order, so a clamped reduce-only exit has no
    second fill to look forward to: the remainder is reported, not left open.
    """
    if order.status != "filled":
        return order
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    if fill is None:  # pragma: no cover - a filled order always wrote its fill
        return order
    short = (
        fill.quantity < intent.quantity - MONEY_QUANTUM
        if intent.side == "sell" and intent.quantity is not None
        else fill.notional_usd < intent.amount_usd - MONEY_QUANTUM
        if intent.side == "buy"
        else False
    )
    if short:
        order.status = "partially_filled"
        session.commit()
    return order


def _exit_evidence(
    *,
    held_qty: Decimal,
    quantity: Decimal,
    reduce_only: bool,
    error: AdapterError,
) -> dict[str, Any]:
    """Why an exit reached no quote: the router's refusal, kept on the order row."""
    return {
        "side": "sell",
        "reduce_only": reduce_only,
        "held_quantity": str(held_qty),
        "requested_quantity": str(quantity),
        "error": {"code": error.code, "message": error.message, "detail": error.detail},
    }


@dataclass(frozen=True)
class _QuotableOrder:
    """What the gates before the quote settled, carried to the fill window after it."""

    placed_by: OrderActor
    book: str
    settlement_wallet_id: str
    bucket_key: str | None
    requested_profile: str | None
    evidence: dict[str, Any]
    entry_protection: list[tuple[str, dict[str, Any]]]
    warnings: list[RiskReason]
    account: str
    held_qty: Decimal
    held_cost: Decimal
    reduce_only: bool
    sized_held_qty: Decimal


async def place_order(
    session: Session,
    payload: OrderRequest,
    settings: Settings,
    dexscreener: DexScreenerClient,
    quotes: QuoteRouter,
    *,
    actor: OrderActor | None = None,
    approved: bool = False,
    resume_order: PaperOrderRow | None = None,
) -> PaperOrderRow:
    """Place a paper order: quote, risk, fill and journal in one transaction.

    Cash, the open-position count and every position are one paper account, so the fill
    window is serialized per *account*, not per token. The quote happens outside a
    transaction (it is network I/O); the replay, order claim and journal then run under one
    in-process lock, and PostgreSQL additionally takes a transaction-scoped advisory lock
    so the guard holds across API processes. A sell whose quoted quantity is no longer
    held is rejected ``POSITION_CHANGED`` rather than resized against a stale quote: the
    trader retries with a fresh, executable size.

    ``actor`` is the authenticated principal the API edge resolved. It is never a request
    field: the service decides the recorded actor from ``strategy_id`` and this parameter
    alone, so a caller that omits it writes ``unknown`` instead of a guessed name. The
    actor is stamped on the order row and on every leg of its journal group.

    An order attributed to an **agent** does not execute on its own while the workspace's
    automation tier is ``manual`` (the default). It is claimed by its idempotency key,
    stored as ``pending_approval`` and queued for a person; the returned row carries the
    refusal reason ``AWAITING_APPROVAL``. Approval is a gate *on* this path, not a second
    one: :func:`approve_order` re-enters this function with ``approved=True`` and the
    stored intent, so the approved order runs Intent → RiskDecision → Quote → Order →
    Fill → Journal like any other.
    """
    prepared = await on_worker(_before_quote, session, payload, settings, actor, resume_order)
    if isinstance(prepared, PaperOrderRow):
        return prepared
    placed_by = prepared.placed_by
    held_qty = prepared.held_qty
    snapshot = await dexscreener.get_token(
        payload.chain, payload.token_address, max_age_seconds=settings.max_mark_age_seconds
    )

    if payload.side == "sell":
        if held_qty <= 0:
            return await on_worker(
                lambda: _reject_new(
                    session, payload, "INSUFFICIENT_POSITION", snapshot=snapshot, actor=placed_by
                )
            )
        quantity = _sell_quantity(
            payload,
            snapshot,
            held_qty,
            prepared.held_cost,
            mark_usable=_mark_can_price(snapshot, settings.max_mark_age_seconds),
        )
        if quantity is None:
            return await on_worker(
                lambda: _reject_new(
                    session, payload, "PRICE_UNKNOWN", snapshot=snapshot, actor=placed_by
                )
            )
        if quantity <= 0:
            return await on_worker(
                lambda: _reject_new(
                    session, payload, "INVALID_AMOUNT", snapshot=snapshot, actor=placed_by
                )
            )
        # Sell providers size by quantity. The USD figure is a metadata hint only and is
        # absent when the market mark is; it never decides the exit's size.
        quote_amount_usd = (
            quantity * snapshot.price_usd
            if snapshot.price_usd is not None and snapshot.price_usd > 0
            else Decimal(0)
        )
        try:
            quote = await quotes.quote(
                chain=payload.chain,
                token_address=payload.token_address,
                side="sell",
                amount_usd=quote_amount_usd,
                quantity=quantity,
            )
        except NoRoute as exc:
            no_route = exc
            # No fill without a route. The refusal is typed and persisted with the
            # router's own evidence instead of disappearing into an HTTP error.
            return await on_worker(
                lambda: _reject_new(
                    session,
                    payload,
                    "EXIT_NO_ROUTE",
                    snapshot=snapshot,
                    quote_json=_exit_evidence(
                        held_qty=held_qty,
                        quantity=quantity,
                        reduce_only=prepared.reduce_only,
                        error=no_route,
                    ),
                    actor=placed_by,
                )
            )
    else:
        try:
            quote = await quotes.quote(
                chain=payload.chain,
                token_address=payload.token_address,
                side="buy",
                amount_usd=payload.amount_usd,
                quantity=None,
            )
        except NoRoute as exc:
            # A stale-mark refusal is a data-quality fact worth recording: the order row
            # persists the router's typed reason (``SNAPSHOT_STALE``), exactly as a
            # kill-switch refusal does. A transient route/timeout failure is not claimed
            # here, so the same idempotency key can retry instead of replaying a refusal.
            if exc.code != "SNAPSHOT_STALE":
                raise
            stale = exc
            return await on_worker(
                lambda: _reject_new(
                    session,
                    payload,
                    stale.code,
                    snapshot=snapshot,
                    quote_json={
                        "side": "buy",
                        "error": {
                            "code": stale.code,
                            "message": stale.message,
                            "detail": stale.detail,
                        },
                    },
                )
            )

    max_mark_age = float(settings.max_mark_age_seconds)
    conflict = price_conflict(quote, snapshot, max_mark_age_seconds=max_mark_age)
    if conflict is not None:
        # The refused quote and the market price stay on the order, so it can be replayed.
        refused = quote
        return await on_worker(
            lambda: _reject_after_quote(
                session,
                payload,
                str(conflict),
                snapshot=snapshot,
                quote=refused,
                settings=settings,
                reduce_only=prepared.reduce_only,
                reasons=(conflict,),
                actor=placed_by,
            )
        )
    quote, capped = cap_paper_quote(quote, snapshot, max_mark_age_seconds=max_mark_age)
    if capped is not None:
        prepared.warnings.append(capped)
    return await on_worker(
        _fill_quoted, session, payload, settings, prepared, snapshot, quote, approved
    )


def _before_quote(
    session: Session,
    payload: OrderRequest,
    settings: Settings,
    actor: OrderActor | None,
    resume_order: PaperOrderRow | None,
) -> PaperOrderRow | _QuotableOrder:
    """Run every gate that needs no market data; a row means the order ended here."""
    placed_by = resolve_actor(session, payload, actor)
    _ORDER_CREATED.set(True)
    _RESUMING.set(resume_order)
    book = book_for_mode(settings.execution_mode)
    if book != BOOK_PAPER:
        # This service is the paper writer. It never books the live book; a live process
        # refuses to start before serving, so reaching here would be a wiring defect.
        raise RuntimeError("the paper order service cannot write the live book")
    ensure_genesis(session, settings.paper_starting_cash_usd, book=book)
    if resume_order is None:
        existing = _find_order(session, payload.idempotency_key)
        if existing is not None:
            return _replay_existing(session, payload, existing)

    # Integrity before any network call. The API schema already refuses these; an
    # internal caller that skips the edge still gets a typed rejection, not a quote.
    if payload.side not in ("buy", "sell"):
        return _reject_new(session, payload, "INVALID_SIDE", actor=placed_by)
    # A sell may be sized by quantity, percent or initials with no USD amount.
    server_sized_sell = payload.side == "sell" and (
        payload.quantity is not None
        or getattr(payload, "sell_percent", None) is not None
        or getattr(payload, "sell_initials", False)
    )
    if payload.amount_usd <= 0 and not server_sized_sell:
        return _reject_new(session, payload, "INVALID_AMOUNT", actor=placed_by)

    # Protection requested at entry is validated before the market read: a ladder of
    # more than three targets, an unknown parameter or a mixed ladder is a typed
    # rejection, never a fill whose arms silently went missing.
    entry_protection: list[tuple[str, dict[str, Any]]] = []
    if payload.side == "buy":
        try:
            entry_protection = _entry_protection(payload)
            for kind, params in entry_protection:
                validate_arm(kind, params)
        except ProtectionValidationError as exc:
            return _reject_new(session, payload, exc.code, actor=placed_by)

    # The operator switch is the broadest gate and it is not scoped by attribution: a REST
    # order, an MCP tool and the web ticket carry no strategy id, so an armed switch must
    # be checked here for every caller. Only a buy can add risk; a sell is bounded by the
    # held quantity and can never open a short, so exits -- including reduce-only
    # protection arms -- still settle while the switch is armed. The refusal happens
    # before the market read and the quote, so it touches no venue and journals nothing.
    # An unreadable switch fails closed with a typed refusal: it never assumes "released"
    # and never raises raw out of the order service.
    if payload.side == "buy":
        try:
            armed = read_kill_switch(session, settings).active
        except Exception:  # noqa: BLE001 - an unreadable switch must refuse the entry
            return _reject_new(session, payload, "KILL_SWITCH_UNAVAILABLE", actor=placed_by)
        if armed:
            return _reject_new(session, payload, "KILL_SWITCH_ARMED", actor=placed_by)
        # A chain-side drift quarantines the account until an operator explains it. It is
        # an entry gate: the ledger and the chain disagree about what is held, so no new
        # risk may be added on that chain while it is open. Exits still settle.
        quarantined = onchain.active_quarantine(session, book=book, chain=payload.chain)
        if quarantined is not None:
            return _reject_new(
                session,
                payload,
                "RECONCILE_DRIFT",
                reasons=(
                    RiskReason(
                        "RECONCILE_DRIFT",
                        detail={"chain": payload.chain, "account": quarantined.account},
                    ),
                ),
                actor=placed_by,
            )

    # Settlement routing is an entry gate. A buy must settle to a wallet that exists for
    # its chain and declares the ledger asset, so a refusal names the chain and the asset
    # asked for instead of guessing an account (CONTRACT I3). A sell is bounded by the
    # held quantity and can never open a short, so the gate must not refuse one: a
    # missing or wrong-asset wallet would otherwise trap an exit, and a reduce-only exit
    # is never blocked by an entry gate. An exit's proceeds settle to its chain's wallet
    # when that wallet is valid, otherwise to the settlement wallet; cash attributed to a
    # wallet row that is gone stays visible in the read model's unallocated bucket.
    wallet, wallet_reason = wallet_for_chain(session, payload.chain)
    if payload.side == "buy":
        if wallet is None or wallet_reason is not None:
            code = wallet_reason or "WALLET_UNKNOWN"
            detail: dict[str, Any] = {"chain": payload.chain}
            if wallet is not None:
                detail["asset"] = wallet.asset
            return _reject_new(
                session,
                payload,
                code,
                reasons=(RiskReason(code, detail=detail),),
                actor=placed_by,
            )
        # The id survives the rollback before the quote network call; the ORM instance need not.
        settlement_wallet_id = wallet.id
    else:
        settlement_wallet_id = (
            wallet.id if wallet is not None and wallet_reason is None else SETTLEMENT_WALLET_ID
        )

    # An agent's bucket is an entry gate. The cap bounds the net cash the agent may
    # deploy, replayed from the journal; an order that would take the deployment past it
    # is refused before the market read and the quote, so it touches no venue and journals
    # nothing. It is entry-only by design: refusing a sell here would let a lowered cap
    # trap a position, and an exit that returns cash is exactly what brings the deployment
    # back inside the cap. The check's evidence names the worst case in dollars.
    #
    # Resolving the bucket is fail-closed for an entry and never for an exit: a strategy
    # lookup that cannot be read refuses a buy rather than silently drawing from no bucket,
    # while a sell still settles with its returned cash left unattributed. That direction is
    # the safe one — an unattributed return keeps the deployment high, so the cap stays
    # tight, and a position is never trapped by a failed read (CONTRACT I3, ADR-0039).
    try:
        bucket_key = buckets.agent_bucket_key(session, placed_by)
    except Exception:  # noqa: BLE001 - an unreadable bucket must refuse the entry
        if payload.side == "buy":
            return _reject_new(
                session,
                payload,
                "AGENT_BUCKET_UNREADABLE",
                reasons=(RiskReason("AGENT_BUCKET_UNREADABLE"),),
                actor=placed_by,
            )
        bucket_key = None
    if payload.side == "buy" and bucket_key is not None:
        refusal = buckets.check(
            session,
            bucket_key,
            _replay(_ledger_rows(session)).bucket_cash.get(bucket_key, Decimal(0)),
            payload.amount_usd,
        )
        if refusal is not None:
            return _reject_new(session, payload, refusal.code, reasons=(refusal,), actor=placed_by)

    # Profile selection is resolved once, from the strategy row and the request together:
    # a strategy's own profile is the floor on risk for its orders, a per-order profile may
    # only tighten it, and the deployment profile is the default when neither names one.
    # See ``resolve_order_profile`` for the precedence and ``docs/API.md`` for the same.
    # An unknown name is a typed rejection and never falls back silently.
    try:
        requested_profile = resolve_order_profile(session, payload, settings)
    except ProfileLoosensStrategy as exc:
        return _reject_new(
            session,
            payload,
            "PROFILE_LOOSENS_STRATEGY",
            reasons=(
                RiskReason(
                    "PROFILE_LOOSENS_STRATEGY",
                    detail={"requested": exc.requested, "strategy": exc.pinned},
                ),
            ),
            actor=placed_by,
            policy_json=policy_evidence(settings, None, payload.amount_usd, payload.strategy_id),
        )
    except ValueError:
        return _reject_new(
            session,
            payload,
            "PROFILE_UNKNOWN",
            actor=placed_by,
            policy_json=policy_evidence(settings, None, payload.amount_usd, payload.strategy_id),
        )
    evidence = policy_evidence(settings, requested_profile, payload.amount_usd, payload.strategy_id)
    profile = trade_profile_from_settings(settings, requested_profile)

    entry_findings: list[RiskReason] = []
    if payload.side == "buy" and profile is not None:
        limits = limits_from_settings(settings, requested_profile)
        # The minimum, the absolute maximum, the percentage of equity and the per-token
        # cap are findings on the person's own sizing, not bad data. Collect them here and
        # resolve them once below, so the preview and the order gate agree on the code and
        # the copy, and a person's over-size ticket still reaches the quote.
        if payload.amount_usd < limits.min_order_usd:
            entry_findings.append(
                RiskReason(
                    "SIZE_BELOW_MIN",
                    detail={"limit": limits.min_order_usd, "value": payload.amount_usd},
                )
            )
        if payload.amount_usd > limits.max_order_usd:
            entry_findings.append(
                RiskReason(
                    "SIZE_ABOVE_MAX",
                    detail={"limit": limits.max_order_usd, "value": payload.amount_usd},
                )
            )
        # Equity itself is integrity: an unknown number is never treated as zero. A cap
        # over known equity is a choice finding, like the per-token cap below.
        replay = _replay(_ledger_rows(session))
        snapshots = _snapshot_index(session)
        equity = _risk_equity(
            replay, snapshots, max_age_seconds=float(settings.max_mark_age_seconds)
        )
        if equity is None:
            entry_findings.append(RiskReason("EQUITY_UNKNOWN"))
        else:
            cap = equity * limits.max_order_pct_of_equity
            if payload.amount_usd > cap:
                entry_findings.append(
                    RiskReason(
                        "SIZE_ABOVE_MAX",
                        detail={"limit": cap, "value": payload.amount_usd},
                    )
                )
        # Per-token exposure including the proposed order.
        existing_value = Decimal(0)
        held_qty, held_cost = replay.positions.get(
            position_account(payload.chain, payload.token_address), (Decimal(0), Decimal(0))
        )
        snap = snapshots.get((payload.chain, payload.token_address))
        mark = snap.price_usd if snap is not None else None
        if mark is not None:
            existing_value = held_qty * mark
        if existing_value + payload.amount_usd > limits.per_token_cap_usd:
            entry_findings.append(
                RiskReason(
                    "POSITION_LIMIT",
                    detail={
                        "limit": limits.per_token_cap_usd,
                        "value": existing_value + payload.amount_usd,
                    },
                )
            )
    entry_blocking, warnings = _choice_verdict(entry_findings, placed_by, settings, session)
    if entry_blocking:
        return _reject_new(
            session,
            payload,
            str(entry_blocking[0]),
            reasons=tuple(entry_blocking),
            actor=placed_by,
            policy_json=evidence,
        )

    account = position_account(payload.chain, payload.token_address)
    held_qty = Decimal(0)
    held_cost = Decimal(0)
    reduce_only = payload.side == "sell" and (
        payload.reduce_only
        or getattr(payload, "sell_percent", None) is not None
        or getattr(payload, "sell_initials", False)
    )
    sized_held_qty = Decimal(0)
    if payload.side == "sell":
        # Size the quote from a read-only snapshot, then close the transaction before the
        # network call. The authoritative read happens again under the position lock.
        held_qty, held_cost = _replay(_ledger_rows(session)).positions.get(
            account, (Decimal(0), Decimal(0))
        )
        sized_held_qty = held_qty

    # Do not hold a transaction open across the quote network call.
    session.rollback()
    return _QuotableOrder(
        placed_by=placed_by,
        book=book,
        settlement_wallet_id=settlement_wallet_id,
        bucket_key=bucket_key,
        requested_profile=requested_profile,
        evidence=evidence,
        entry_protection=entry_protection,
        warnings=warnings,
        account=account,
        held_qty=held_qty,
        held_cost=held_cost,
        reduce_only=reduce_only,
        sized_held_qty=sized_held_qty,
    )


@dataclass
class _PaperOrderRun:
    """What is paper about one order that runs through :class:`ExecutionPipeline`.

    The pipeline owns the stages and their order, exactly as it does for a live order.
    This object supplies the parts that differ: a venue whose receipt is the quote, the
    risk gate that lets a person pass their own limits, the approval and limit-price gates,
    and a journal sink that books the fill, the order and its protection together. Every
    method runs inside the account lock and the caller's one transaction, so nothing here
    can be half written. The quote was read before the lock, because a network call must
    not hold it.
    """

    session: Session
    payload: OrderRequest
    settings: Settings
    prepared: _QuotableOrder
    snapshot: TokenSnapshot
    quoted: Quote
    order: PaperOrderRow
    replay: Replay
    held_qty: Decimal
    exit_only: bool
    fill_quantity: Decimal
    notional: Decimal
    approved: bool
    fee: Decimal = Decimal(0)
    funded_shortfall: Decimal = Decimal(0)
    funding_audit: dict[str, Any] | None = None
    # True once a stage has written the order's outcome itself.
    settled: bool = False
    failure: Exception | None = None

    def execute(self, held_cost: Decimal) -> PaperOrderRow:
        payload = self.payload
        self.fee = quantize_money(
            _fill_fee(self.notional, self.quoted, self.settings), field="fee_usd"
        )
        pipeline = ExecutionPipeline(
            venue=self,
            sink=self,
            kill_switch=KillSwitch(
                read=lambda: read_kill_switch(self.session, self.settings).active
            ),
            risk=self.risk,
            session_scope=self,
            mode="paper",
        )
        intent = Intent(
            side=payload.side,
            amount_usd=payload.amount_usd if payload.side == "buy" else self.notional,
            chain=payload.chain,
            token_address=payload.token_address,
            idempotency_key=payload.idempotency_key,
            quantity=None if payload.side == "buy" else self.fill_quantity,
            reduce_only=self.exit_only,
            strategy_id=payload.strategy_id,
            risk_profile=self.prepared.requested_profile,
            actor=self.prepared.placed_by.owner or None,
        )
        position = PositionState(
            chain=payload.chain,
            token_address=payload.token_address,
            symbol=self.snapshot.symbol or "",
            quantity=self.held_qty,
            cost_usd=held_cost,
        )
        # This is a worker thread with no loop of its own; the pipeline gets a private one.
        result = asyncio.run(pipeline.run(intent, snapshot=self.snapshot, position=position))
        if self.failure is not None:
            raise self.failure
        if self.settled:
            return self.order
        # The pipeline refused: by the risk gate below, or by one of its own checks.
        self._record_quote()
        self.order.policy_json = self._policy()
        if self.funding_audit is not None:
            self.order.funding_json = self.funding_audit
        return _mark_rejected(
            self.session,
            self.order,
            result.reason or "RISK_DENIED",
            reasons=result.risk_decision.reasons or None,
        )

    def _record_quote(self) -> None:
        self.order.quote_kind = self.quoted.kind
        self.order.quote_json = _record(
            self.quoted, self.notional, self.settings, reduce_only=self.exit_only
        )

    def _policy(self) -> dict[str, Any]:
        warnings = [warning.to_dict() for warning in self.prepared.warnings]
        return {**self.prepared.evidence, "warnings": warnings}

    # --- venue ---------------------------------------------------------------------------

    async def quote(self, intent: Intent) -> Quote:
        """The routed quote at the size this fill trades."""
        if intent.side == "buy":
            return replace(self.quoted, amount_in=self.notional, amount_out=self.fill_quantity)
        return replace(self.quoted, amount_in=self.fill_quantity, amount_out=self.notional)

    async def submit(self, order: Order, signed: object | None = None) -> Fill:
        """The synthesized receipt: a paper order fills at its quote. Nothing is sent."""
        return Fill(
            order_id=order.id,
            side=order.side,
            quantity=order.quantity,
            price_usd=order.quote.price,
            notional_usd=order.amount_usd,
            fee_usd=self.fee,
            receipt={"venue": "paper", "quote_kind": self.quoted.kind},
        )

    # --- risk ----------------------------------------------------------------------------

    def risk(
        self,
        *,
        intent: Intent,
        snapshot: TokenSnapshot | None = None,
        quote: Quote | None = None,
        position: PositionState | None = None,
        limits: RiskLimits | None = None,
        equity_usd: Decimal | None = None,
        open_positions: int = 0,
        daily_realized_pnl_usd: Decimal = Decimal(0),
    ) -> RiskDecision:
        """The paper decision, from the account as it stands inside the lock."""
        if quote is None:
            # Every gate that needs no quote ran in ``_before_quote``.
            return RiskDecision(allowed=True, reasons=())
        session, settings, payload = self.session, self.settings, self.payload
        warnings = self.prepared.warnings
        mark = self.snapshot.price_usd
        # The equity the risk gate sizes against is priced under the account read's own
        # freshness policy (``_risk_equity``): a stale or unknown mark on another held
        # token withholds it, so no entry is sized from an old number. ``evaluate_order``
        # only consults equity for a buy, so an exit is never blocked by this.
        equity = _risk_equity(
            self.replay,
            _snapshot_index(session),
            max_age_seconds=float(settings.max_mark_age_seconds),
        )
        _, findings = evaluate_order(
            request=OrderRequest(
                chain=payload.chain,
                token_address=payload.token_address,
                side=payload.side,
                amount_usd=self.notional,
                idempotency_key=payload.idempotency_key,
                strategy_id=payload.strategy_id,
                reduce_only=self.exit_only,
            ),
            snapshot=self.snapshot,
            quote=self.quoted,
            current_position_value_usd=self.held_qty
            * (mark if mark is not None else self.quoted.price),
            open_positions=_open_positions(self.replay),
            daily_realized_pnl_usd=self.replay.daily_realized,
            limits=limits_from_settings(settings, self.prepared.requested_profile),
            equity_usd=equity,
        )
        # The pure gate stays fail closed; only the caller split turns a choice finding
        # into a warning for a person. An agent, strategy or plugin keeps every finding
        # as a refusal, and a reduce-only exit still has no entry findings to split.
        blocking, passed = _choice_verdict(findings, self.prepared.placed_by, settings, session)
        recorded = {str(warning) for warning in warnings}
        for warning in passed:
            if str(warning) not in recorded:
                warnings.append(warning)
                recorded.add(str(warning))
        reasons = tuple(blocking)
        if not reasons and payload.side == "buy":
            reasons = self._fund()
        return RiskDecision(allowed=not reasons, reasons=reasons, warnings=tuple(warnings))

    def _fund(self) -> tuple[RiskReason, ...]:
        """Whether paper cash covers this buy, or the capped no-risk top-up may."""
        cash, settings = self.replay.cash, self.settings
        if cash >= self.notional + self.fee:
            return ()
        if not settings.paper_no_risk:
            return (RiskReason("INSUFFICIENT_CASH"),)
        shortfall = (self.notional + self.fee) - cash
        cap = settings.paper_no_risk_topup_cap_usd
        if shortfall > cap:
            # A shortfall past the cap is a refusal, not a smaller funded amount: the
            # ticket stays whole or it does not trade. Record the decision and alert.
            self.funding_audit = _funding_audit(
                self.order.id, cash, cash, shortfall, settings, TOPUP_TRIGGER
            )
            _alert_topup_cap(self.order.id, shortfall, cap)
            return (RiskReason("TOPUP_CAP_REACHED"),)
        self.funded_shortfall = shortfall
        return ()

    # --- the gates between an allowed order and its fill -----------------------------------

    def check(self, intent: Intent, order: Order, *, notional_usd: Decimal, now: datetime) -> None:
        """Bucket, approval, limit price and accounting period, in that order."""
        for gate in (self._bucket_gate, self._approval_gate, self._limit_gate, self._period_gate):
            code = gate()
            if code is not None:
                self.settled = True
                raise OrderScopeRefused(code)

    def _refuse(self, code: str, reasons: Any = None) -> str:
        self._record_quote()
        _mark_rejected(self.session, self.order, code, reasons=reasons)
        return code

    def _bucket_gate(self) -> str | None:
        # The bucket gate ran before the quote; this is the same gate on the authoritative
        # replay inside the fill window, now priced at the worst case (the quoted notional
        # plus the fill fee). It is entry-only for the same reason, and a person approving
        # a stored agent order re-enters here, so an approval cannot outrun the cap.
        bucket_key = self.prepared.bucket_key
        if self.payload.side != "buy" or bucket_key is None:
            return None
        refusal = buckets.check(
            self.session,
            bucket_key,
            self.replay.bucket_cash.get(bucket_key, Decimal(0)),
            self.notional,
            fee_usd=self.fee,
        )
        return None if refusal is None else self._refuse(refusal.code, reasons=(refusal,))

    def _approval_gate(self) -> str | None:
        # An automated order stops here unless its user has a consented full-auto tier:
        # risk has run, the quote and its cost sheet are on the order, and the server's
        # verdict is recorded as evidence for the person. Nothing is journaled. This is a
        # gate *on* the path — an approved order re-enters this same window with its
        # stored intent — never a second path. An unreadable queue refuses the order
        # here rather than letting it fill, and a full_auto setting whose consent record
        # cannot be proven refuses with AUTOMATION_CONSENT_REQUIRED instead of being read
        # as manual.
        placed_by = self.prepared.placed_by
        if self.approved or not requires_automation_gate(placed_by):
            return None
        session, settings, payload = self.session, self.settings, self.payload
        mode_user = approvals.ordering_user(placed_by, settings)
        mode = agent_permissions.mode_for(session, mode_user, settings)
        # An unreadable switch is unknown, not released. New risk is refused with
        # the integrity code and a reduce-only exit is queued for a person, the same
        # shape as an armed switch in ``decide``; it never raises raw out of here.
        try:
            kill_switch_active: bool | None = read_kill_switch(session, settings).active
        except Exception:  # noqa: BLE001 - unknown is not "released"
            kill_switch_active = None
        if kill_switch_active is None:
            permission: agent_permissions.Outcome = "queue" if self.exit_only else "refuse"
            permission_code = "KILL_SWITCH_UNAVAILABLE"
        else:
            permission, permission_code = agent_permissions.decide(
                mode=mode,
                effect="trade",
                amount_usd=payload.amount_usd,
                limit_usd=settings.max_order_usd,
                kill_switch_active=kill_switch_active,
                exit_only=self.exit_only,
            )
        agent_permissions.record_decision(
            session,
            user=mode_user,
            effect="trade",
            mode=mode,
            outcome=permission,
            code=permission_code,
            amount_usd=payload.amount_usd,
            order_id=self.order.id,
        )
        if permission == "refuse":
            return self._refuse(permission_code)
        probe = approvals.health(session, settings, mode_user)
        if not probe.readable:
            return self._refuse("APPROVAL_STATE_UNREADABLE")
        if probe.consent_required:
            return self._refuse("AUTOMATION_CONSENT_REQUIRED")
        if permission != "queue" and probe.tier != approvals.MANUAL:
            return None
        self._record_quote()
        decision = {
            "stage": "post_quote",
            "allowed": True,
            "reasons": [],
            "warnings": [warning.to_dict() for warning in self.prepared.warnings],
            "quote": self.quoted.to_dict(),
            "cost_preview": _preview_cost(self.notional, self.quoted, settings).to_dict(),
            "rerun_at_execution": True,
        }
        try:
            approvals.expire_due(session, settings)
            approvals.record_proposal(session, self.order, payload, decision, settings)
        except Exception:  # noqa: BLE001 - a queue write failure must fail closed
            session.rollback()
            stored = _find_order(session, payload.idempotency_key)
            self.order = (
                _mark_rejected(session, stored, "APPROVAL_STATE_UNREADABLE")
                if stored is not None
                else _reject_new(session, payload, "APPROVAL_STATE_UNREADABLE", actor=placed_by)
            )
            return "APPROVAL_STATE_UNREADABLE"
        session.refresh(self.order)
        return "AWAITING_APPROVAL"

    def _limit_gate(self) -> str | None:
        # A limit order only fills at its price or better. Every gate above has now
        # run - the post-quote risk decision, the bucket re-check and the approval
        # queue - so an uncrossed price parks the row open with its intent recorded.
        # A later pass resumes that same row through this same path, which runs the
        # gates again under the fill lock; cash is checked there, never overdrawn.
        limit_price = self.payload.limit_price
        if limit_price is None or _limit_crossed(self.payload.side, self.quoted.price, limit_price):
            return None
        self.order.policy_json = self._policy()
        _park_limit_order(
            self.session, self.order, self.payload, self.quoted, exit_only=self.exit_only
        )
        return "LIMIT_NOT_CROSSED"

    def _period_gate(self) -> str | None:
        # A closed accounting period refuses a leg dated inside it. The guard is here, just
        # before the write, so a period locked while the quote was in flight still stops
        # the journal; nothing has been written yet and the order is marked rejected.
        try:
            ledger_periods.assert_unlocked(self.session, book=self.prepared.book, when=utcnow())
        except ledger_periods.PeriodLocked as exc:
            _mark_rejected(
                self.session,
                self.order,
                "PERIOD_LOCKED",
                reasons=(
                    RiskReason(
                        "PERIOD_LOCKED",
                        detail={"period_id": exc.period_id, "chain": self.payload.chain},
                    ),
                ),
            )
            return "PERIOD_LOCKED"
        return None

    # --- journal sink ----------------------------------------------------------------------

    def append(self, journal: Journal) -> None:
        """Book the fill, the order and its protection, sealed in one commit."""
        try:
            self._book(journal)
        except Exception as exc:
            # The pipeline reports a sink failure as a result; the caller needs the error,
            # because it still has to roll the whole transaction back.
            self.failure = exc
            raise
        self.settled = True

    def _book(self, journal: Journal) -> None:
        session, payload, order = self.session, self.payload, self.order
        placed_by, book, fill = self.prepared.placed_by, journal.book, journal.fill
        stamp = utcnow()
        if self.funded_shortfall > 0:
            # The no-risk top-up is settlement capital, not a venue settlement: its
            # cash leg names the settlement wallet so the journal says where the money
            # went. The ``funding:USD`` contra leg is not a cash account and carries
            # no wallet id. It is settlement capital from outside the account, not the
            # agent's own cash coming back, so it carries no bucket: the trade's own cash
            # legs already charge the bucket the full ticket, and crediting the top-up
            # here would cancel part of that charge — room the bucket never had. Only an
            # exit returns cash to a bucket.
            append_group(
                session,
                funding_entries(self.funded_shortfall),
                group_id=f"funding:{order.id}",
                book=book,
                stamp=stamp,
                attribution=lambda entry: {
                    "wallet_id": SETTLEMENT_WALLET_ID if entry.account == cash_account() else None,
                    "actor_kind": placed_by.kind,
                    "actor_id": placed_by.id,
                },
            )
        # Who owns the position this fill touches decides who its cash belongs to. A buy
        # opens shares for the bucket that will own them (the caller's, or none for a
        # person). An exit credits the bucket that owns the shares — never the caller, so a
        # person closing an agent's position returns the agent's cash, a protection arm
        # with no actor returns it too, and an agent selling a person's position gets no
        # credit it never earned.
        cash_bucket = (
            self.prepared.bucket_key
            if fill.side == "buy"
            else _sell_attribution(
                self.replay.position_claims.get(self.prepared.account, {}), fill.quantity
            )
        )

        def attribution(entry: LedgerEntry) -> dict[str, Any]:
            # A reader of ``ledger_entries`` alone learns who placed the order, without
            # joining back to ``paper_orders``. Only cash moves a bucket's deployment, so a
            # position or fee leg names neither a wallet nor a bucket.
            cash = entry.account == cash_account()
            return {
                "wallet_id": self.prepared.settlement_wallet_id if cash else None,
                "bucket_id": cash_bucket if cash else None,
                "actor_kind": placed_by.kind,
                "actor_id": placed_by.id,
            }

        session.add(
            PaperFillRow(
                id=new_id(),
                order_id=order.id,
                chain=payload.chain,
                token_address=payload.token_address,
                side=fill.side,
                quantity=fill.quantity,
                price_usd=fill.price_usd,
                notional_usd=fill.notional_usd,
                fee_usd=fill.fee_usd,
                quote_kind=self.quoted.kind,
                created_at=stamp,
            )
        )
        append_group(
            session,
            journal.entries,
            group_id=order.id,
            book=book,
            stamp=stamp,
            attribution=attribution,
        )
        order.status = "filled"
        order.filled_at = stamp
        # The order row records what executed, not what was asked for. A sell's
        # proceeds are the route's output: clamped to the held quantity, priced by
        # the venue and quantized to the money quantum, so the requested figure
        # disagrees with its own fill (issue #860). What was asked for stays in
        # ``policy_json`` as ``resolved_amount_usd``, the amount the gate measured
        # before the quote. An unfilled order keeps its requested amount.
        order.amount_usd = fill.notional_usd
        self._record_quote()
        order.policy_json = self._policy()
        if self.funded_shortfall > 0:
            order.reason = "SHORTFALL_FUNDED"
            order.reasons = _structured_reasons(RiskReason("SHORTFALL_FUNDED"))
            order.funding_json = _funding_audit(
                order.id,
                self.replay.cash,
                self.replay.cash + self.funded_shortfall,
                self.funded_shortfall,
                self.settings,
                TOPUP_TRIGGER,
            )
        if payload.side == "buy" and self.prepared.entry_protection:
            self._arm_protection()
        ledger_seal.commit(session)

    def _arm_protection(self) -> None:
        # Protection arms requested at entry are written in this same transaction as
        # the fill, so a position never exists without the protection its ticket
        # asked for. Each arm names the order that opened it and the position account
        # is the arm's chain and token, so the row reads back with the position.
        from . import protection as protection_service

        session, payload, order = self.session, self.payload, self.order
        # No autoflush here: the seal verifies the persisted tape before the new
        # legs are flushed, and the arm's own profile/event reads would otherwise
        # push the fill's ledger rows ahead of that check. An exit never fails a
        # fill: one armed exit of each kind per position is a database invariant
        # (#877), so a kind already armed (for instance a stop left armed by an
        # earlier ticket on this token) is left alone and reported on the order
        # instead of colliding with the index and rolling the fill back.
        skipped: list[str] = []
        with session.no_autoflush:
            armed_kinds = set(
                session.scalars(
                    select(ProtectionArmRow.kind).where(
                        ProtectionArmRow.book == BOOK_PAPER,
                        ProtectionArmRow.chain == payload.chain,
                        ProtectionArmRow.token_address == payload.token_address,
                        ProtectionArmRow.status == "armed",
                    )
                ).all()
            )
            for kind, params in self.prepared.entry_protection:
                if kind in armed_kinds:
                    skipped.append(kind)
                    continue
                protection_service.create_arm(
                    session,
                    chain=payload.chain,
                    token_address=payload.token_address,
                    token_symbol=self.snapshot.symbol or payload.token_address,
                    kind=kind,
                    params=params,
                    order_id=order.id,
                    commit=False,
                    require_position=False,
                    origin="entry_protection",
                )
        if skipped:
            policy = dict(order.policy_json or {})
            policy_warnings: list[dict[str, Any]] = list(policy.get("warnings") or [])
            policy_warnings.extend(
                RiskReason(
                    "ARM_ALREADY_ARMED",
                    message=(
                        "entry protection was not armed: a "
                        f"{kind.replace('_', ' ')} is already armed for this position"
                    ),
                    detail={"kind": kind},
                ).to_dict()
                for kind in skipped
            )
            order.policy_json = {**policy, "warnings": policy_warnings}


def _fill_quoted(
    session: Session,
    payload: OrderRequest,
    settings: Settings,
    prepared: _QuotableOrder,
    snapshot: TokenSnapshot,
    quote: Quote,
    approved: bool,
) -> PaperOrderRow:
    """Re-check the order against the quote and book it, all under the fill lock."""
    placed_by = prepared.placed_by
    evidence = prepared.evidence
    account = prepared.account
    sized_held_qty = prepared.sized_held_qty
    snapshot = _attach_quote_price(snapshot, quote)

    with _serialized_paper_fill(session):
        # The gate above ran before the market read and the quote. Re-read the persisted
        # switch inside the fill window so an operator who arms mid-flight is obeyed by
        # the order this intent is about to book, not only by the next one. Only a buy
        # adds risk: an exit must still settle, as it does at the first gate. An
        # unreadable switch refuses the buy with a typed code, never a raw exception.
        if payload.side == "buy":
            try:
                armed = read_kill_switch(session, settings).active
            except Exception:  # noqa: BLE001 - fail closed; place_order returns, never raises
                return _reject_after_quote(
                    session,
                    payload,
                    "KILL_SWITCH_UNAVAILABLE",
                    snapshot=snapshot,
                    quote=quote,
                    settings=settings,
                    actor=placed_by,
                )
            if armed:
                return _reject_after_quote(
                    session,
                    payload,
                    "KILL_SWITCH_ARMED",
                    snapshot=snapshot,
                    quote=quote,
                    settings=settings,
                    actor=placed_by,
                )

        # Replay under the lock: this is the only position view the fill may use.
        replay = _replay(_ledger_rows(session), day_start=_day_start())
        held_qty, held_cost = replay.positions.get(account, (Decimal(0), Decimal(0)))
        # An exit is either explicitly flagged or sized to the whole position. The bound
        # is computed from the authoritative held quantity, never from the pre-quote
        # read, so a position that grew in between makes this a partial sell again.
        exit_only = payload.side == "sell" and (
            payload.reduce_only
            or getattr(payload, "sell_percent", None) is not None
            or getattr(payload, "sell_initials", False)
            or (held_qty > 0 and quote.amount_in >= held_qty - MONEY_QUANTUM)
        )

        if payload.side == "sell":
            if held_qty <= 0:
                return _reject_after_quote(
                    session,
                    payload,
                    "INSUFFICIENT_POSITION",
                    snapshot=snapshot,
                    quote=quote,
                    settings=settings,
                    reduce_only=exit_only,
                    actor=placed_by,
                )
            # A percent or initials exit is a share of the position, sized before the
            # quote. If the position moved while the quote was in flight, that quoted
            # quantity no longer expresses the request: refuse and let the trader retry
            # with a fresh size instead of silently leaving (or over-selling) a remainder.
            if (
                getattr(payload, "sell_percent", None) is not None
                or getattr(payload, "sell_initials", False)
            ) and held_qty != sized_held_qty:
                return _reject_after_quote(
                    session,
                    payload,
                    "POSITION_CHANGED",
                    snapshot=snapshot,
                    quote=quote,
                    settings=settings,
                    reduce_only=exit_only,
                    actor=placed_by,
                )
            # Never fill a quantity that another writer already spent. A smaller quote is
            # fine (the position grew); a larger quote is stale and must be re-priced.
            if quote.amount_in > held_qty + MONEY_QUANTUM:
                return _reject_after_quote(
                    session,
                    payload,
                    "POSITION_CHANGED",
                    snapshot=snapshot,
                    quote=quote,
                    settings=settings,
                    reduce_only=exit_only,
                    actor=placed_by,
                )
            fill_quantity = min(quote.amount_in, held_qty)
            notional = (
                quote.amount_out
                if fill_quantity == quote.amount_in
                else exact_product(fill_quantity, quote.price)
            )
        else:
            fill_quantity = quote.amount_out
            notional = quote.amount_in
        # Every USD figure the journal writes is a whole minor unit. A partial sell
        # derives its notional from quantity * price, so quantize it once here, at the
        # ledger boundary, half-even (docs/LEDGER.md).
        notional = quantize_money(notional, field="notional_usd")

        try:
            order, created = _claim_or_existing(session, payload, placed_by)
            if not created:
                return order
            order.policy_json = evidence
            record_snapshot(session, snapshot)

            if fill_quantity <= 0 or notional <= 0:
                order.quote_kind = quote.kind
                # ``_record`` needs a positive notional for the cost sheet; a malformed
                # zero-size quote has no cost, only the route evidence.
                order.quote_json = {
                    "quote": quote.to_dict(),
                    "reduce_only": exit_only,
                    "held_quantity": str(held_qty),
                }
                return _mark_rejected(session, order, "EXIT_NO_ROUTE" if exit_only else "NO_ROUTE")

            run = _PaperOrderRun(
                session=session,
                payload=payload,
                settings=settings,
                prepared=prepared,
                snapshot=snapshot,
                quoted=quote,
                order=order,
                replay=replay,
                held_qty=held_qty,
                exit_only=exit_only,
                fill_quantity=fill_quantity,
                notional=notional,
                approved=approved,
            )
            return run.execute(held_cost)
        except Exception:  # noqa: BLE001 - never leave a half-written fill group staged
            session.rollback()
            raise


def cancel_open_order(session: Session, order_id: str) -> PaperOrderRow:
    """Cancel a resting limit order under the same lock the matcher fills it in.

    Only an ``open`` order can be cancelled: a pending order is a request still in
    flight and a filled or rejected one is already final, so their status is never
    overwritten by a late cancel.
    """
    with _serialized_paper_fill(session):
        row = session.get(PaperOrderRow, order_id)
        if row is None:
            raise OrderNotFound(order_id)
        if row.status != "open":
            raise OrderNotCancellable(row.status)
        row.status = "cancelled"
        session.commit()
    session.refresh(row)
    return row


async def match_open_orders(
    session: Session,
    settings: Settings,
    dexscreener: DexScreenerClient,
    quotes: QuoteRouter,
    *,
    actor: OrderActor = UNKNOWN_ACTOR,
    order_id: str | None = None,
) -> list[PaperOrderRow]:
    """One matching pass over resting limit orders.

    A crossed order resumes through the one write path, so its risk gate, quote, fill
    and journal are the same as a market order's. A stored intent that cannot be read
    is rejected with the taxonomy's own code instead of guessing a request.
    """
    query = (
        select(PaperOrderRow)
        .where(PaperOrderRow.status == "open")
        .order_by(PaperOrderRow.created_at)
    )
    if order_id is not None:
        query = query.where(PaperOrderRow.id == order_id)
    rows = await on_worker(lambda: list(session.scalars(query).all()))
    results: list[PaperOrderRow] = []
    for row in rows:
        intent = _limit_intent_from_row(row)
        if intent is None:

            def _reject_invalid(row: PaperOrderRow = row) -> None:
                row.status = "rejected"
                row.reason = "APPROVAL_INTENT_INVALID"
                row.reasons = _structured_reasons(RiskReason("APPROVAL_INTENT_INVALID"))
                session.commit()

            await on_worker(_reject_invalid)
            results.append(row)
            continue
        # A resting order only exists after the approval gate passed, so the resume is
        # the approved execution of that same intent; re-queueing it would ask twice.
        updated = await place_order(
            session,
            intent,
            settings,
            dexscreener,
            quotes,
            actor=_order_actor(row),
            approved=True,
            resume_order=row,
        )
        results.append(await on_worker(_settle_limit_fill, session, updated, intent))
    return results


async def approve_order(
    session: Session,
    approval_id: str,
    settings: Settings,
    dexscreener: DexScreenerClient,
    quotes: QuoteRouter,
    *,
    person: OrderActor,
    note: str | None = None,
) -> tuple[OrderApprovalRow, PaperOrderRow]:
    """Execute the stored order behind one approval, as the person who decided it.

    Only a person may approve. The stored intent is what executes — never a body sent with
    the decision — through :func:`place_order` itself, so the approved order runs the same
    Intent → RiskDecision → Quote → Order → Fill → Journal path. The decision claim is
    committed before execution, so a concurrent second approval is refused rather than
    filling twice.
    """
    approvals.require_person(person)
    row = await on_worker(approvals.lock, session, approval_id)
    if row is None:
        raise approvals.ApprovalNotFound()
    now = utcnow()
    status = approvals.effective_status(row, now, max_age_seconds=approvals.ttl_seconds(settings))
    if status == approvals.EXPIRED:
        await on_worker(approvals.expire, session, row, now=now)
        raise approvals.ApprovalError("APPROVAL_EXPIRED", "the approval window closed")
    if status != approvals.PENDING:
        raise approvals.ApprovalError(
            "APPROVAL_NOT_PENDING", f"this approval is {status}, not pending"
        )
    payload = approvals.intent_from_dict(row.intent)
    order = await on_worker(session.get, PaperOrderRow, row.order_id)
    if order is None:
        raise approvals.ApprovalIntentInvalid("the stored order row is gone")
    await on_worker(approvals.claim_decision, session, row, person=person, note=note, now=now)
    try:
        placed = await place_order(
            session,
            payload,
            settings,
            dexscreener,
            quotes,
            actor=_order_actor(order),
            approved=True,
            resume_order=order,
        )
    except Exception as exc:  # noqa: BLE001 - the claim is spent; record why it failed
        await on_worker(session.rollback)
        current = await on_worker(approvals.get, session, approval_id)
        if current is not None and current.status == approvals.APPROVED:
            code = getattr(exc, "code", None) or exc.__class__.__name__
            await on_worker(approvals.fail_unexecuted, session, current, str(code))
        raise
    await on_worker(approvals.finish, session, row, placed)
    return row, placed


def _order_actor(order: PaperOrderRow) -> OrderActor:
    """The actor already recorded on a stored order, for its approved execution.

    An approval only exists for an agent order, but the row is the authority: it carries
    the kind and id written when the agent proposed the order, so the fill is attributed
    to that same agent rather than to the person who approved it.
    """
    if order.actor_kind is None or order.actor_id is None:
        return UNKNOWN_ACTOR
    return OrderActor(order.actor_kind, order.actor_id)


def reject_order(
    session: Session,
    approval_id: str,
    *,
    person: OrderActor,
    note: str,
) -> OrderApprovalRow:
    """Refuse the stored order behind one approval, recording the person's reason."""
    approvals.require_person(person)
    reason = (note or "").strip()
    if not reason:
        raise approvals.ApprovalError(
            "APPROVAL_DECISION_NOTE_INVALID", "a rejection needs a reason"
        )
    row = approvals.lock(session, approval_id)
    if row is None:
        raise approvals.ApprovalNotFound()
    now = utcnow()
    status = approvals.effective_status(row, now)
    if status == approvals.EXPIRED:
        approvals.expire(session, row, now=now)
        raise approvals.ApprovalError("APPROVAL_EXPIRED", "the approval window closed")
    if status != approvals.PENDING:
        raise approvals.ApprovalError(
            "APPROVAL_NOT_PENDING", f"this approval is {status}, not pending"
        )
    approvals.refuse_decision(session, row, person=person, note=reason, now=now)
    return row


# One paper account means one fill window. Serializing every fill is deliberately
# boring: it makes cash, open-position count and every position agree at commit time.
# The quote network call stays outside this lock.
_PAPER_ORDER_LOCK = threading.Lock()


@contextmanager
def _serialized_paper_fill(session: Session) -> Iterator[None]:
    """Serialize the read-claim-fill window for the single paper account.

    PostgreSQL adds an advisory transaction lock so two API processes cannot both spend
    the same cash or position. SQLite tests and the single-process API use the in-process
    lock. READ COMMITTED is required: each statement must see the winner's committed rows
    after the advisory lock is granted.
    """
    with _PAPER_ORDER_LOCK:
        lock_paper_account(session)
        yield
