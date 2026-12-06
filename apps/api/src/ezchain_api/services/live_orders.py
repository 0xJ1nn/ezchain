"""Live order routes behind the one write path.

The browser never builds an order and never supplies a quote: it asks to prepare an order,
signs the exact unsigned bytes the executor built, then submits the signature. Everything
that writes goes through :class:`UserSignedOrderFlow`, whose journal reaches the ledger
through the same sink as a paper fill. This module adds no second accounting route.

Live is never enabled here. The mode comes from the server-derived gate state, and an order
is refused when the derived mode is not ``live``. The tests inject a fake mode and fake
venue ports; no gate record is signed, no key is created and no venue is contacted.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol, runtime_checkable

from ezchain_api.mode import ExecutionModeState, LiveGateRefused
from ezchain_core import ApprovedIntent
from ezchain_core.execution import Order
from ezchain_core.reason_codes import GATE_NOT_MET
from ezchain_executor import (
    UserSignedOrderFlow,
    WalletFlowRefused,
    WalletPrepared,
    WalletSignature,
)

OrderStatusValue = Literal["prepared", "submitted", "refused"]


class LiveOrdersRefused(RuntimeError):
    """A live order stopped before a write. ``code`` is the recorded reason."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class LiveOrderStatus:
    """A mode-tagged projection of one order; never an accountant."""

    order_id: str
    mode: Literal["live"]
    status: OrderStatusValue
    approval_digest: str | None = None
    transaction_hash: str | None = None
    reason: str | None = None
    replayed: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "order_id": self.order_id,
            "mode": self.mode,
            "status": self.status,
            "approval_digest": self.approval_digest,
            "transaction_hash": self.transaction_hash,
            "reason": self.reason,
            "replayed": self.replayed,
        }


@dataclass(frozen=True)
class LiveOrderInput:
    """The only facts a client may supply: what to trade and its idempotency key."""

    chain: str
    token_address: str
    side: Literal["buy", "sell"]
    amount_usd: Decimal
    idempotency_key: str
    actor: str


@dataclass(frozen=True)
class PricedOrder:
    """The quoted order and the approval derived from it.

    ``cluster``, ``recipient`` and ``program_id`` come from the venue composition, not the
    request body: a client that could name them could ask the wallet to sign a different
    trade than the one the engine priced.
    """

    order: Order
    approved: ApprovedIntent


@runtime_checkable
class PricedOrderFactory(Protocol):
    """The engine's quote and risk decision, injected at the edge."""

    def build(self, value: LiveOrderInput) -> PricedOrder: ...


@runtime_checkable
class LiveModeProvider(Protocol):
    """The derived mode; it is never a request field."""

    def mode(self) -> ExecutionModeState: ...


class SettingsModeProvider:
    """The deployment mode, read from the one gate derivation on every request."""

    def __init__(self, settings: object) -> None:
        self.settings = settings

    def mode(self) -> ExecutionModeState:
        # Imported lazily so a test that injects a fake provider never imports the gate.
        from ..mode import derive_execution_mode

        return derive_execution_mode(self.settings)  # type: ignore[arg-type]


class LiveOrderService:
    """Prepare, submit and read one live order, always through the executor flow."""

    def __init__(
        self,
        *,
        flow: UserSignedOrderFlow,
        orders: PricedOrderFactory,
        modes: LiveModeProvider,
    ) -> None:
        self.flow = flow
        self.orders = orders
        self.modes = modes
        self._prepared: dict[str, tuple[WalletPrepared, PricedOrder]] = {}
        self._statuses: dict[str, LiveOrderStatus] = {}
        self._owners: dict[str, str] = {}

    def _require_live(self) -> None:
        try:
            state = self.modes.mode()
        except LiveGateRefused as exc:
            raise LiveOrdersRefused(exc.code, exc.public_message()) from None
        if state.mode != "live" or not state.live_available:
            raise LiveOrdersRefused(GATE_NOT_MET, "live execution is not available in this build")

    async def prepare(self, value: LiveOrderInput) -> WalletPrepared:
        """Build, bind, simulate and hold the exact bytes the wallet will sign.

        A key already prepared by another principal is a conflict: preparing again would
        replace the holder's bytes and status, which is an overwrite of someone else's
        order rather than an idempotent retry.
        """
        self._require_live()
        held = self._owners.get(value.idempotency_key)
        if held is not None and held != value.actor:
            raise LiveOrdersRefused(
                "IDEMPOTENCY_CONFLICT", "this idempotency key belongs to another order"
            )
        priced = self.orders.build(value)
        if priced.order.idempotency_key != value.idempotency_key or (
            priced.approved.idempotency_key != value.idempotency_key
        ):
            raise LiveOrdersRefused(
                "IDEMPOTENCY_CONFLICT", "the priced order does not match the request"
            )
        try:
            prepared = await self.flow.prepare(priced.approved, value.chain)
        except WalletFlowRefused as exc:
            self._statuses[value.idempotency_key] = LiveOrderStatus(
                order_id=value.idempotency_key, mode="live", status="refused", reason=exc.code
            )
            self._owners[value.idempotency_key] = value.actor
            raise LiveOrdersRefused(exc.code, str(exc)) from None
        self._prepared[value.idempotency_key] = (prepared, priced)
        self._owners[value.idempotency_key] = value.actor
        self._statuses[value.idempotency_key] = LiveOrderStatus(
            order_id=value.idempotency_key,
            mode="live",
            status="prepared",
            approval_digest=prepared.approval_digest,
        )
        return prepared

    def _owned(self, order_id: str, principal: str) -> None:
        """A prepared order is a bearer capability: only its principal may name it.

        An id that belongs to another principal answers exactly like an unknown one, so
        the route cannot be used to discover or overwrite someone else's order.
        """
        if not principal or self._owners.get(order_id) != principal:
            raise LiveOrdersRefused("NOT_FOUND", "no order with this id")

    async def submit(
        self,
        order_id: str,
        principal: str,
        *,
        signature: WalletSignature | None = None,
        transaction_hash: str | None = None,
    ) -> LiveOrderStatus:
        """Verify the wallet's answer, broadcast or confirm, then journal the receipt.

        Solana returns a signature over the prepared bytes and the executor broadcasts it.
        An EIP-1193 wallet sent the transaction itself and returns its hash; the executor
        reads the chain back and compares it with the approved transaction before booking.
        """
        self._require_live()
        self._owned(order_id, principal)
        pending = self._prepared.get(order_id)
        if pending is None:
            raise LiveOrdersRefused("NOT_FOUND", "no prepared order with this id")
        prepared, priced = pending
        try:
            if prepared.wallet_transaction is not None:
                if not transaction_hash:
                    raise WalletFlowRefused(
                        "VENUE_ERROR", "this chain is signed by the wallet; send its hash"
                    )
                result = await self.flow.complete_wallet_broadcast(
                    prepared, transaction_hash, priced.order
                )
            else:
                if signature is None:
                    raise WalletFlowRefused(
                        "VENUE_ERROR", "this chain expects the wallet's signature"
                    )
                result = await self.flow.complete(prepared, signature, priced.order)
        except WalletFlowRefused as exc:
            self._statuses[order_id] = LiveOrderStatus(
                order_id=order_id, mode="live", status="refused", reason=exc.code
            )
            raise LiveOrdersRefused(exc.code, str(exc)) from None
        status = LiveOrderStatus(
            order_id=order_id,
            mode="live",
            status="submitted",
            approval_digest=prepared.approval_digest,
            transaction_hash=result.transaction_hash,
            replayed=result.replayed,
        )
        self._statuses[order_id] = status
        return status

    def status(self, order_id: str, principal: str) -> LiveOrderStatus:
        """The mode-tagged status; unknown ids are unknown, never a guessed fill."""
        self._require_live()
        self._owned(order_id, principal)
        status = self._statuses.get(order_id)
        if status is None:
            raise LiveOrdersRefused("NOT_FOUND", "no order with this id")
        return status


__all__ = [
    "LiveModeProvider",
    "LiveOrderInput",
    "LiveOrderService",
    "LiveOrderStatus",
    "LiveOrdersRefused",
    "PricedOrder",
    "PricedOrderFactory",
    "SettingsModeProvider",
]
