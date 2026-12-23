# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live composition: the one pipeline, wired only when every precondition holds.

ADR-0060 §8 lists what must be true before a live order can exist: the derived mode is
live, the executor ships in this build, a signed gate record verifies, a durable outbox is
configured, every enabled chain has a venue and an RPC endpoint, and the signer process
answers for the configured key. :func:`build_live_execution` checks them in that order and
returns nothing when one is missing, so the live routes keep answering 503. It never
changes the mode and never holds a key.

A person's order needs the confirm token of the quote they were shown. An order no person
approved is sent to the signer process as unattended, where it must fit the scope the
operator set on the host.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from sqlalchemy.orm import Session

from ezchain_adapters import DexScreenerClient, JupiterClient, get_chain
from ezchain_adapters.chains.solana_live import (
    JupiterLiveVenue,
    SolanaEffectSimulation,
    SolanaRpc,
)
from ezchain_adapters.chains.solana_swap import JUPITER_PROGRAM, SOLANA_CHAIN, SOLANA_CLUSTER
from ezchain_core import (
    ApprovedIntent,
    AutomationSetting,
    ExecutionResult,
    Intent,
    KeyHandle,
    LiveDayUsage,
    Order,
    OrderRequest,
    PositionState,
    PreparedTransaction,
    Quote,
    SignedTransaction,
    to_minor_units,
    utcnow,
)
from ezchain_core.ledger import BOOK_LIVE, position_account
from ezchain_core.reason_codes import (
    AUTOMATION_CONSENT_REQUIRED,
    CUSTODY_OWNER_MISMATCH,
    RECONCILE_DRIFT,
    RISK_ACK_REQUIRED,
)
from ezchain_engine import OrderRejected
from ezchain_executor import (
    ExecutionPipeline,
    FileAttemptLog,
    KillSwitch,
    SigningBoundary,
    SigningRefused,
)
from ezchain_executor.agent_scope import OrderScopeRefused

from ..config import Settings
from ..mode import ExecutionModeState, LiveGateRefused, derive_execution_mode
from ..offload import on_worker
from . import approvals, onchain, paper
from .executor_reconcile import LedgerJournalSink
from .ledger_read import ledger_rows
from .live_book import ensure_live_genesis
from .system_flags import read_kill_switch
from .vault_daemon import (
    VaultDaemonClient,
    VaultDaemonConfigRefused,
    VaultDaemonRefused,
    VaultDaemonSigner,
)

logger = logging.getLogger(__name__)

# The transaction expires after about a minute and a half; the submit waits past that, so
# a normal expiry is proven inside the order instead of being left to reconciliation.
SUBMIT_TIMEOUT_SECONDS = 120.0
CONFIRM_SECONDS = 30
# A confirmed order trades at a fresh quote. One that pays more than this beyond the price
# the person saw is a different trade, so it is refused and shown again.
CONFIRM_PRICE_TOLERANCE = Decimal("0.01")
_MAX_REMEMBERED = 256


class LiveExecutionRefused(RuntimeError):
    """A live request stopped before the pipeline. ``code`` is the recorded reason."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


class RpcCall(Protocol):
    """One JSON-RPC request; the API's shared, bounded client satisfies it."""

    async def call(self, url: str, method: str, params: list[Any]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class LiveQuote:
    """What a person is asked to confirm, and the token that proves they saw it."""

    side: Literal["buy", "sell"]
    amount_in: Decimal
    amount_out: Decimal
    min_amount_out: Decimal
    price_usd: Decimal
    network_fee_usd: Decimal | None
    max_priority_fee_lamports: int
    confirm_token: str
    expires_at: datetime


@dataclass(frozen=True)
class LiveStatus:
    """One order's state, read from the ledger and the outbox, never from memory."""

    order_id: str
    status: Literal["filled", "pending", "refused", "failed", "unknown"]
    transaction_hash: str | None = None
    reason: str | None = None


class ConfirmTokens:
    """Signed, short-lived proofs of the quote a person was shown.

    The secret lives for one process, so a restart asks for a new confirmation. The token
    binds the person, the exact trade and the price; it carries no authority of its own.
    """

    def __init__(self, *, now: Callable[[], datetime] = utcnow) -> None:
        self._secret = secrets.token_bytes(32)
        self._now = now

    def _mac(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _trade(intent: Intent) -> list[str | None]:
        return [
            intent.actor,
            intent.chain,
            intent.token_address,
            intent.side,
            format(intent.amount_usd.normalize(), "f") if intent.side == "buy" else None,
            None if intent.quantity is None else format(intent.quantity.normalize(), "f"),
        ]

    def issue(self, intent: Intent, price: Decimal) -> tuple[str, datetime]:
        expires = self._now() + timedelta(seconds=CONFIRM_SECONDS)
        stamp, shown = str(int(expires.timestamp())), format(price, "f")
        body = json.dumps([*self._trade(intent), stamp, shown], separators=(",", ":"))
        return f"{stamp}.{shown}.{self._mac(body)}", expires

    def price(self, token: str, intent: Intent) -> Decimal | None:
        """The confirmed price, or ``None`` when the token is not for this exact trade now."""
        stamp, _, rest = token.partition(".")
        shown, _, mac = rest.rpartition(".")
        if not stamp.isascii() or not stamp.isdigit() or len(stamp) > 12 or not shown:
            return None
        body = json.dumps([*self._trade(intent), stamp, shown], separators=(",", ":"))
        if not hmac.compare_digest(self._mac(body).encode(), mac.encode()):
            return None
        if self._now() >= datetime.fromtimestamp(int(stamp), UTC):
            return None
        return Decimal(shown)


@dataclass
class OrderAuthority:
    """Who approved each order, told to the pipeline's scope stage and to the signer.

    The pipeline calls :meth:`check` after the quote and before anything is built. The
    answer is kept for the signer, which only receives the approval: an order nobody is
    recorded for is unattended with no value, which the signer process refuses.
    """

    confirmed: dict[str, Decimal] = field(default_factory=dict)
    _notional: OrderedDict[str, tuple[bool, Decimal]] = field(default_factory=OrderedDict)

    def check(
        self, intent: Intent, order: Order, *, notional_usd: Decimal, now: datetime
    ) -> object | None:
        shown = self.confirmed.get(intent.key)
        if shown is not None:
            price = _unit_price(intent.side, order.quote)
            worse = price - shown if intent.side == "buy" else shown - price
            if worse > shown * CONFIRM_PRICE_TOLERANCE:
                raise OrderScopeRefused(
                    "QUOTE_EXPIRED", "the price moved past the quote that was confirmed"
                )
        self._notional[intent.key] = (shown is None, notional_usd)
        while len(self._notional) > _MAX_REMEMBERED:
            self._notional.popitem(last=False)
        return None

    def for_approval(self, approved: ApprovedIntent) -> tuple[bool, Decimal | None]:
        return self._notional.pop(approved.idempotency_key, (True, None))


@dataclass(frozen=True)
class DaemonTransactionSigner:
    """The pipeline's signer: one public handle, signed for by the signer process."""

    signer: VaultDaemonSigner
    handle: KeyHandle
    authority: OrderAuthority

    @property
    def fingerprint(self) -> str:
        return self.handle.fingerprint

    def sign(self, prepared: PreparedTransaction, approved: ApprovedIntent) -> SignedTransaction:
        unattended, notional = self.authority.for_approval(approved)
        try:
            return self.signer.sign(
                prepared, approved, self.handle, unattended=unattended, notional_usd=notional
            )
        except VaultDaemonRefused as exc:
            raise SigningRefused(exc.reason or _DAEMON_CODES.get(exc.error, _UNREACHABLE)) from None


_UNREACHABLE = "VAULT_UNREACHABLE"
_DAEMON_CODES = {"VAULT_LOCKED": "VAULT_LOCKED", "not_approved": "VAULT_APPROVAL_DENIED"}


def _unit_price(side: str, quote: Quote) -> Decimal:
    """USD per token on either side, from the quote's own amounts."""
    usd, tokens = (
        (quote.amount_in, quote.amount_out)
        if side == "buy"
        else (quote.amount_out, quote.amount_in)
    )
    return usd / tokens


@dataclass
class LiveExecution:
    """Live orders for one owner's wallet, all through one :class:`ExecutionPipeline`."""

    pipeline: ExecutionPipeline
    venue: JupiterLiveVenue
    owner: str
    settings: Settings
    session_factory: Callable[[], Session]
    dexscreener: DexScreenerClient
    authority: OrderAuthority
    tokens: ConfirmTokens = field(default_factory=ConfirmTokens)

    # -- a person's order ----------------------------------------------------------------

    def _require_person(self, actor: str, *, person: bool) -> None:
        if not person:
            raise LiveExecutionRefused(
                AUTOMATION_CONSENT_REQUIRED, "a live order here needs a person, not an agent key"
            )
        if actor != self.owner:
            raise LiveExecutionRefused(
                CUSTODY_OWNER_MISMATCH, "the signing key belongs to another principal"
            )

    async def exit_quantity(self, chain: str, token_address: str) -> Decimal:
        """The whole live position, for an exit that names no size of its own."""

        def read() -> Decimal:
            with self.session_factory() as session:
                return live_position(session, chain, token_address).quantity

        held = await on_worker(read)
        if held <= 0:
            raise LiveExecutionRefused("INSUFFICIENT_POSITION", "there is no position to close")
        return held

    async def preview(self, intent: Intent, *, person: bool) -> LiveQuote:
        """Price one trade for the confirm step. It builds and signs nothing."""
        self._require_person(intent.actor or "", person=person)
        probe = replace(intent, idempotency_key=f"preview:{secrets.token_hex(8)}")
        try:
            quote = await self.venue.quote(probe)
        except Exception as exc:  # noqa: BLE001 - an unpriced trade is a refusal
            raise LiveExecutionRefused(getattr(exc, "code", None) or "NO_QUOTE") from None
        price = _unit_price(intent.side, quote)
        token, expires = self.tokens.issue(intent, price)
        assert quote.min_amount_out is not None  # the venue refuses a quote without a floor
        return LiveQuote(
            side=intent.side,
            amount_in=quote.amount_in,
            amount_out=quote.amount_out,
            min_amount_out=quote.min_amount_out,
            price_usd=price,
            network_fee_usd=quote.network_fee_usd,
            max_priority_fee_lamports=self.venue.max_priority_fee_lamports,
            confirm_token=token,
            expires_at=expires,
        )

    async def place_confirmed(
        self, intent: Intent, *, confirm_token: str, person: bool
    ) -> ExecutionResult:
        """Run a person's order; the token must be for this exact trade and still fresh."""
        self._require_person(intent.actor or "", person=person)
        shown = self.tokens.price(confirm_token, intent)
        if shown is None:
            raise LiveExecutionRefused(
                RISK_ACK_REQUIRED, "confirm the current quote before sending a live order"
            )
        if intent.key in self.authority.confirmed:
            raise LiveExecutionRefused("IDEMPOTENCY_CONFLICT", "this order is already running")
        self.authority.confirmed[intent.key] = shown
        try:
            return await self._run(intent)
        finally:
            self.authority.confirmed.pop(intent.key, None)

    # -- an order no person approved -----------------------------------------------------

    async def place_order(self, request: OrderRequest) -> str:
        """The engine's port: strategies and protection exits, always unattended.

        A strategy order names its rule, so the pipeline asks for the owner's automation
        consent. A protection exit does not: arming it was the person's decision, and
        refusing it would leave a stop that never fires. Both still need the scope the
        operator set in the signer process.
        """
        order_id = f"order:{request.idempotency_key}"
        # The engine asks again after a crash. An order the ledger already holds is that
        # order's answer, never a second trade.
        if (await on_worker(self._status, order_id)).status == "filled":
            return order_id
        result = await self._run(
            Intent(
                side=request.side,
                amount_usd=request.amount_usd,
                chain=request.chain,
                token_address=request.token_address,
                idempotency_key=request.idempotency_key,
                quantity=request.quantity,
                reduce_only=request.reduce_only,
                strategy_id=request.strategy_id,
                strategy_version=request.strategy_version,
                risk_profile=request.risk_profile,
                actor=self.owner,
                automation=f"strategy:{request.strategy_id}" if request.strategy_id else None,
            )
        )
        if result.status not in ("filled", "partially_filled"):
            raise OrderRejected(result.reason or result.status, order_id=order_id)
        return order_id

    # -- shared --------------------------------------------------------------------------

    async def _run(self, intent: Intent) -> ExecutionResult:
        if intent.side == "buy" and await on_worker(self._quarantined, intent.chain):
            raise LiveExecutionRefused(
                RECONCILE_DRIFT, "the ledger and the chain disagree; entries wait for a review"
            )
        snapshot = await self.dexscreener.get_token(
            intent.chain,
            intent.token_address,
            max_age_seconds=self.settings.max_mark_age_seconds,
        )
        equity, open_positions, realized = await on_worker(self._account)
        return await self.pipeline.run(
            intent,
            snapshot=snapshot,
            equity_usd=equity,
            open_positions=open_positions,
            daily_realized_pnl_usd=realized,
        )

    def _quarantined(self, chain: str) -> bool:
        with self.session_factory() as session:
            return onchain.active_quarantine(session, book=BOOK_LIVE, chain=chain) is not None

    def _account(self) -> tuple[Decimal | None, int, Decimal]:
        with self.session_factory() as session:
            return paper.risk_account(
                session, book=BOOK_LIVE, max_age_seconds=float(self.settings.max_mark_age_seconds)
            )

    def _position(self, intent: Intent) -> PositionState:
        with self.session_factory() as session:
            return live_position(session, intent.chain, intent.token_address)

    async def reconcile(self) -> None:
        """Settle what an earlier process sent, before this one sends anything."""
        await self.pipeline.reconcile()

    async def status(self, order_id: str, actor: str) -> LiveStatus:
        """An order's state after any restart: the ledger first, then the outbox."""
        if actor != self.owner:
            return LiveStatus(order_id, "unknown")
        return await on_worker(self._status, order_id)

    def _status(self, order_id: str) -> LiveStatus:
        with self.session_factory() as session:
            rows = [
                row for row in ledger_rows(session, BOOK_LIVE) if row.group_id == f"fill:{order_id}"
            ]
        attempts = self.pipeline.attempts
        sent = attempts.outcome(order_id)
        digest = None if sent is None else sent.attempt.transaction_digest
        if rows:
            return LiveStatus(order_id, "filled", digest)
        if sent is not None:
            # A claim marked journaled without rows is not a fill the ledger knows about.
            state: Literal["pending", "failed"] = "failed" if sent.state == "failed" else "pending"
            return LiveStatus(order_id, state, digest, sent.reason)
        refusals = attempts.refusals(order_id=order_id)
        if refusals:
            return LiveStatus(order_id, "refused", reason=refusals[-1].reason)
        return LiveStatus(order_id, "unknown")


@dataclass(frozen=True)
class Precondition:
    """One thing that must hold before a live pipeline may exist."""

    id: str
    ok: bool
    detail: str
    reason_code: str | None = None


def signer_client(settings: Settings) -> VaultDaemonClient:
    return VaultDaemonClient.from_settings(settings)


@dataclass(frozen=True)
class SignerState:
    """What the signer process answers about itself. Every field is public."""

    configured: bool
    reachable: bool = False
    unlocked: bool = False
    handle_id: str | None = None
    address: str | None = None
    fingerprint: str | None = None
    scopes: tuple[Mapping[str, Any], ...] = ()
    reason: str | None = None


def signer_state(
    settings: Settings, client: Callable[[Settings], VaultDaemonClient] = signer_client
) -> SignerState:
    """The configured key's public facts and the owner's own unattended bounds."""
    handle_id, owner = settings.live_signer_handle, settings.live_signer_owner
    if not handle_id or not owner:
        return SignerState(False, reason="VAULT_UNKNOWN_HANDLE")
    try:
        daemon = client(settings)
    except VaultDaemonConfigRefused:
        return SignerState(False, handle_id=handle_id, reason=_UNREACHABLE)
    try:
        status = daemon.status()
        account = daemon.address_for_account(handle_id)
    except VaultDaemonRefused as exc:
        code = "VAULT_UNKNOWN_HANDLE" if exc.error == "unknown_account" else _UNREACHABLE
        return SignerState(True, handle_id=handle_id, reason=code)
    return SignerState(
        configured=True,
        reachable=True,
        unlocked=status.unlocked,
        handle_id=handle_id,
        address=account.address,
        fingerprint=account.fingerprint,
        scopes=tuple(scope for scope in status.scopes if scope.get("owner") == owner),
        reason=None if status.unlocked else "VAULT_LOCKED",
    )


def outbox_precondition(settings: Settings) -> Precondition:
    if (settings.executor_outbox_path or "").strip():
        return Precondition("live_outbox", True, "a durable outbox is configured")
    return Precondition(
        "live_outbox",
        False,
        "EZCHAIN_EXECUTOR_OUTBOX_PATH is not set, so a sent order would leave no record",
        "RECONCILIATION_FAILED",
    )


def venue_precondition(settings: Settings) -> Precondition:
    """Every enabled chain declares a live venue; the capability decides, not its name."""
    chains = sorted(settings.live_spend_limits().enabled_chains)
    missing = [
        name for name in chains if (meta := get_chain(name)) is None or not meta.live_execute
    ]
    if chains and not missing:
        return Precondition("live_venue", True, f"a live venue exists for {', '.join(chains)}")
    detail = f"no live venue exists for {', '.join(missing)}" if missing else "no chain is enabled"
    return Precondition("live_venue", False, detail, "LIVE_CHAIN_NOT_ENABLED")


def signer_precondition(
    settings: Settings, client: Callable[[Settings], VaultDaemonClient] = signer_client
) -> Precondition:
    """The signer process answers, knows the configured key, and has it unlocked."""

    def no(detail: str, code: str) -> Precondition:
        return Precondition("vault_daemon", False, detail, code)

    handle_id, owner = settings.live_signer_handle, settings.live_signer_owner
    if not handle_id or not owner:
        return no("no signing key and owner are configured", "VAULT_UNKNOWN_HANDLE")
    try:
        status = client(settings).status()
    except VaultDaemonConfigRefused:
        return no("the signer process is not configured", _UNREACHABLE)
    except VaultDaemonRefused:
        return no("the signer process does not answer", _UNREACHABLE)
    if handle_id not in status.accounts:
        return no("the signer process does not hold the configured key", "VAULT_UNKNOWN_HANDLE")
    if not status.unlocked:
        return no("the signer process is locked", "VAULT_LOCKED")
    return Precondition("vault_daemon", True, "the signer process answers and is unlocked")


async def build_live_execution(
    settings: Settings,
    session_factory: Callable[[], Session],
    *,
    dexscreener: DexScreenerClient,
    jupiter: JupiterClient,
    call: RpcCall,
    client: Callable[[Settings], VaultDaemonClient] = signer_client,
    derive: Callable[[Settings], ExecutionModeState] = derive_execution_mode,
) -> LiveExecution | None:
    """The live service, or ``None`` with the missing piece logged.

    A locked signer does not stop the build: the operator unlocks it for a session, and
    every signature asks again. Everything else is fixed for the life of the process.
    """
    if settings.execution_mode != "live":
        return None
    try:
        state = derive(settings)
    except LiveGateRefused as exc:
        logger.warning("live execution is not composed: %s", exc.public_message())
        return None
    if state.mode != "live" or not state.live_available:
        return None
    chains = sorted(settings.live_spend_limits().enabled_chains)
    for item in (outbox_precondition(settings), venue_precondition(settings)):
        if not item.ok:
            logger.warning("live execution is not composed: %s", item.detail)
            return None
    signer = await on_worker(signer_precondition, settings, client)
    if not signer.ok and signer.reason_code != "VAULT_LOCKED":
        logger.warning("live execution is not composed: %s", signer.detail)
        return None
    url = settings.chain_rpc_urls.get(SOLANA_CHAIN, "").strip()
    if chains != [SOLANA_CHAIN] or not url:
        logger.warning("live execution is not composed: no RPC endpoint for the live chain")
        return None
    assert settings.live_signer_handle and settings.live_signer_owner  # checked above
    daemon = client(settings)
    account = await on_worker(daemon.address_for_account, settings.live_signer_handle)
    handle = KeyHandle(
        handle_id=account.handle_id,
        owner=settings.live_signer_owner,
        custody="local_vault",
        chain=SOLANA_CHAIN,
        address=account.address,
        fingerprint=account.fingerprint,
    )
    cap = settings.live_max_priority_fee_lamports
    rpc = SolanaRpc(url=url, call=call)
    venue = JupiterLiveVenue(
        client=jupiter, rpc=rpc, wallet=account.address, max_priority_fee_lamports=cap
    )
    funds = await venue.usdc_balance()
    if not funds:
        logger.warning("live execution is not composed: the trading wallet holds no USDC")
        return None

    def read_switch() -> bool:
        with session_factory() as session:
            return read_kill_switch(session, settings).active

    def usage(_: Intent) -> LiveDayUsage:
        with session_factory() as session:
            return live_day_usage(session)

    def open_book() -> None:
        with session_factory() as session:
            ensure_live_genesis(session, funds)

    def consent(user: str) -> AutomationSetting:
        with session_factory() as session:
            return approvals.automation_setting(session, settings, user)

    await on_worker(open_book)
    authority = OrderAuthority()
    pipeline = ExecutionPipeline(
        venue=venue,
        sink=LedgerJournalSink(session_factory, book=BOOK_LIVE),
        kill_switch=KillSwitch(read=read_switch),
        limits=paper.limits_from_settings(settings),
        timeout_seconds=SUBMIT_TIMEOUT_SECONDS,
        attempts=FileAttemptLog(str(settings.executor_outbox_path).strip()),
        signing=SigningBoundary(
            cluster=SOLANA_CLUSTER,
            recipient=account.address,
            program_id=JUPITER_PROGRAM,
            adapter=venue,
            signer=DaemonTransactionSigner(VaultDaemonSigner(daemon), handle, authority),
            decoder=venue,
        ),
        simulation=SolanaEffectSimulation(rpc, max_priority_fee_lamports=cap),
        mode="live",
        automation_settings=consent,
        session_scope=authority,
        live_limits=settings.live_spend_limits(),
        live_usage=usage,
    )
    live = LiveExecution(
        pipeline=pipeline,
        venue=venue,
        owner=settings.live_signer_owner,
        settings=settings,
        session_factory=session_factory,
        dexscreener=dexscreener,
        authority=authority,
    )

    async def position(intent: Intent) -> PositionState:
        return await on_worker(live._position, intent)

    pipeline.position_source = position
    # A restart settles what the last process sent before this one sends anything.
    await live.reconcile()
    return live


def live_position(session: Session, chain: str, token_address: str) -> PositionState:
    """The live book's own position: what an exit is bounded to."""
    replay = paper.project_ledger(ledger_rows(session, BOOK_LIVE))
    quantity, cost = replay.positions.get(
        position_account(chain, token_address), (Decimal(0), Decimal(0))
    )
    return PositionState(chain, token_address, "", quantity, cost)


def live_day_usage(session: Session) -> LiveDayUsage:
    """What the live book bought and lost since midnight UTC, in minor units."""
    start = paper.day_start()
    rows = ledger_rows(session, BOOK_LIVE)
    bought = sum(
        (
            row.usd_value
            for row in rows
            if row.account.startswith("position:")
            and row.amount > 0
            and _aware(row.created_at) >= start
        ),
        Decimal(0),
    )
    realized = paper.project_ledger(rows, day_start=start).daily_realized
    return LiveDayUsage(
        notional_minor=to_minor_units(bought),
        realized_loss_minor=to_minor_units(max(-realized, Decimal(0))),
    )


def _aware(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
