# SPDX-License-Identifier: AGPL-3.0-or-later
"""The swap lifecycle behind a quote provider: build, simulate, submit, status.

`docs/CHAINS.md` §2 names five methods a venue adapter owns. The quote half already lives in
each provider; this module adds the other four without inventing a second execution path and
without a signing surface. A build is an *unsigned* transaction the executor may later sign
(#527's work); a submit here is a **paper broadcaster** that fills at the price the quote
already proved. Nothing in this module holds a key, signs a transaction or reaches a chain.

Two integrity checks ride with the build, because they are the two ways a build can stop
matching the quote the trader saw:

* **quote expiry** — a quote past its TTL is refused with ``QUOTE_EXPIRED`` before any HTTP
  call, so a swap is never built from a price nobody can honour;
* **route divergence** — the payload the swap is built from must still name the same pair,
  the same route identity and a minimum that does not exceed the expected out. A mismatch is
  refused with ``QUOTE_ROUTE_DIVERGED``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, cast, runtime_checkable

from ezchain_core import Quote, SourceRef, utcnow

from .errors import AdapterError

SwapState = Literal[
    "quoted", "built", "simulated", "submitted", "confirmed", "failed", "expired", "unknown"
]


class SwapRefused(AdapterError):
    """A lifecycle refusal with the reason code the caller records."""


class QuoteExpired(SwapRefused):
    code = "QUOTE_EXPIRED"


class QuoteRouteDiverged(SwapRefused):
    code = "QUOTE_ROUTE_DIVERGED"


class SimulationFailed(SwapRefused):
    code = "SIMULATION_FAILED"


class IdempotencyConflict(SwapRefused):
    """The same key named a different build; replaying it would settle another order."""

    code = "IDEMPOTENCY_CONFLICT"


class QuoteSlippageWidened(SwapRefused):
    """A build asks for a looser slippage than the quote the trader saw was priced at."""

    code = "QUOTE_SLIPPAGE_TOO_HIGH"


@dataclass(frozen=True)
class SwapBuild:
    """One built, unsigned swap transaction and the quote it was built from.

    ``rent_lamports`` and ``priority_fee_lamports`` are the chain charges the build
    reported: the rent-exempt deposit for an account it created and the priority fee.
    ``network_fee_usd`` prices those lamports when the venue's own quote implies a SOL
    price; ``None`` means the cost is unknown, never zero.
    """

    chain: str
    quote: Quote
    transaction: str
    last_valid_block_height: int | None
    simulation_error: str | None
    source: SourceRef
    rent_lamports: int | None = None
    priority_fee_lamports: int | None = None
    network_fee_usd: Decimal | None = None


@dataclass(frozen=True)
class SwapSimulation:
    """What the venue's own simulation said before anything is signed."""

    ok: bool
    code: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class SwapReceipt:
    """A paper fill at the quote's effective price. Never a live receipt.

    ``fee_usd`` is the venue fee the quote carried. ``rent_lamports`` and
    ``priority_fee_lamports`` are the chain charges of the build this receipt settles,
    and ``network_fee_usd`` is their USD price when known. Together they reconcile the
    receipt: every cost is claimed, and an unpriced cost stays unknown rather than zero.
    """

    order_id: str
    chain: str
    token_in: str
    token_out: str
    side: str
    amount_in: Decimal
    amount_out: Decimal
    price: Decimal
    fee_usd: Decimal
    at: datetime
    mode: Literal["paper"] = "paper"
    rent_lamports: int | None = None
    priority_fee_lamports: int | None = None
    network_fee_usd: Decimal | None = None


@dataclass(frozen=True)
class SwapStatus:
    order_id: str
    state: SwapState
    receipt: SwapReceipt | None = None
    reason: str | None = None


@runtime_checkable
class VenueLifecycle(Protocol):
    """The five methods §2 promises, with a paper-only submit."""

    kind: str

    async def quote(self, request: Any) -> Quote: ...

    async def build_swap(
        self, quote: Quote, *, user_public_key: str, slippage_bps: int | None = None
    ) -> SwapBuild: ...

    async def simulate(self, build: SwapBuild) -> SwapSimulation: ...

    async def submit(
        self, build: SwapBuild, *, idempotency_key: str | None = None
    ) -> SwapReceipt: ...

    async def status(self, order_id: str) -> SwapStatus: ...


def _dec(value: object) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (ArithmeticError, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _build_fingerprint(build: SwapBuild) -> str:
    """What one idempotency key is allowed to name: this exact order, from this quote.

    The key and the payload travel together. Without this, a key reused with another
    chain, pair, side, size or route would replay the first receipt, which is the one
    thing idempotency must never do.
    """
    quote = build.quote
    return "|".join(
        (
            quote.chain,
            quote.token_in,
            quote.token_out,
            quote.side,
            str(quote.amount_in),
            str(quote.amount_out),
            quote.route or "",
            quote.source.observed_at.isoformat(),
        )
    )


def _route_labels(payload: dict[str, Any]) -> list[str]:
    plan = payload.get("routePlan")
    if not isinstance(plan, list):
        return []
    labels: list[str] = []
    for step in plan:
        info = step.get("swapInfo") if isinstance(step, dict) else None
        label = info.get("label") if isinstance(info, dict) else None
        if isinstance(label, str) and label and label not in labels:
            labels.append(label)
    return labels


def ensure_quote_fresh(
    quote: Quote, *, max_age_seconds: float, now: datetime | None = None
) -> None:
    """Refuse a quote older than its TTL, or one dated ahead of the clock.

    A future-dated quote is a clock fault, not a fresh read: building from it would hide a
    broken source, so it is refused with the same code.
    """
    current = now or utcnow()
    skew = quote.source.future_skew_seconds(current)
    if skew > 0:
        raise QuoteExpired(
            "the quote is dated ahead of the clock",
            detail=f"skew={skew:.3f}s",
        )
    age = quote.source.age_seconds(current)
    if age > max_age_seconds:
        raise QuoteExpired(
            "the quote is older than its time-to-live",
            detail=f"age={age:.3f}s budget={max_age_seconds:g}s",
        )


def _approved_slippage_bps(quote: Quote) -> Decimal | None:
    """The slippage the quote was priced at, as the venue's own payload records it."""
    raw = quote.raw
    if not isinstance(raw, dict):
        return None
    return _dec(raw.get("slippageBps"))


def ensure_slippage_within_quote(quote: Quote, slippage_bps: int | None) -> None:
    """Refuse a build that asks for a looser slippage than the quote was priced at.

    A quote is an offer at one slippage: its ``slippageBps`` is the floor the venue priced
    and the minimum the trader accepted. A build that widens it silently moves the floor
    after the trader saw it, so it is refused. Narrowing is allowed. A quote that records
    no approved slippage cannot prove a looser build is inside it, so a build that asks
    for any non-default slippage against one is refused rather than assumed safe.
    """
    if slippage_bps is None:
        return
    approved = _approved_slippage_bps(quote)
    if approved is None:
        raise QuoteSlippageWidened(
            "the quote records no approved slippage to compare the build with",
            detail=f"requested={slippage_bps}bps",
        )
    if Decimal(slippage_bps) > approved:
        raise QuoteSlippageWidened(
            "the build's slippage is looser than the quote's",
            detail=f"requested={slippage_bps}bps approved={approved:g}bps",
        )


def ensure_quote_matches_payload(quote: Quote) -> None:
    """Refuse a build whose payload no longer describes the quoted pair or route.

    The swap request carries ``quote.raw`` verbatim. If its mints, route identity or
    minimum have moved away from the envelope the trader saw, the build would settle a
    different trade than the one priced, so it is refused instead.
    """
    raw = quote.raw
    if not isinstance(raw, dict) or not raw:
        raise QuoteRouteDiverged("the quote carries no payload to build from")
    if raw.get("inputMint") != quote.token_in or raw.get("outputMint") != quote.token_out:
        raise QuoteRouteDiverged(
            "the quote payload names a different pair",
            detail=f"payload={raw.get('inputMint')}->{raw.get('outputMint')}",
        )
    labels = _route_labels(raw)
    if labels and " > ".join(labels) != (quote.route or ""):
        raise QuoteRouteDiverged(
            "the quote payload's route no longer matches the quoted route",
            detail=f"payload={' > '.join(labels)} quoted={quote.route}",
        )
    expected = _dec(raw.get("outAmount"))
    threshold = _dec(raw.get("otherAmountThreshold"))
    if expected is None or expected <= 0:
        raise QuoteRouteDiverged("the quote payload has no expected output")
    if threshold is not None and threshold > expected:
        raise QuoteRouteDiverged(
            "the quote payload's minimum exceeds its expected output",
            detail=f"minimum={threshold} expected={expected}",
        )


class PaperBroadcaster:
    """A broadcaster that fills at the quote's own effective price.

    It is the paper mode of the same lifecycle: no signature, no cluster, no receipt from a
    chain. The fill it returns is exact — ``amount_out`` at ``price`` — so a paper result
    answers the same question a live fill would, without pretending to have moved funds.
    """

    def __init__(self, *, clock: Any = None) -> None:
        self._clock = clock
        self._receipts: dict[str, tuple[str, SwapReceipt]] = {}

    def submit(self, build: SwapBuild, *, idempotency_key: str | None = None) -> SwapReceipt:
        quote = build.quote
        order_id = idempotency_key or (
            f"paper:jupiter:{quote.token_in}:{quote.token_out}:{quote.amount_in}:"
            f"{quote.source.observed_at.isoformat()}"
        )
        fingerprint = _build_fingerprint(build)
        existing = self._receipts.get(order_id)
        if existing is not None:
            stored_fingerprint, receipt = existing
            if stored_fingerprint != fingerprint:
                raise IdempotencyConflict(
                    "the idempotency key was already used for a different order",
                    detail=f"order={order_id}",
                )
            return receipt
        at = self._clock() if callable(self._clock) else utcnow()
        receipt = SwapReceipt(
            order_id=order_id,
            chain=quote.chain,
            token_in=quote.token_in,
            token_out=quote.token_out,
            side=quote.side,
            amount_in=quote.amount_in,
            amount_out=quote.amount_out,
            price=quote.price,
            fee_usd=quote.fee_usd,
            at=at,
            rent_lamports=build.rent_lamports,
            priority_fee_lamports=build.priority_fee_lamports,
            network_fee_usd=build.network_fee_usd,
        )
        self._receipts[order_id] = (fingerprint, receipt)
        return receipt

    def status(self, order_id: str) -> SwapStatus:
        stored = self._receipts.get(order_id)
        receipt = None if stored is None else stored[1]
        if receipt is None:
            return SwapStatus(order_id=order_id, state="unknown")
        return SwapStatus(order_id=order_id, state="confirmed", receipt=receipt)


class JupiterVenue:
    """Jupiter's lifecycle over the existing quote client, paper-only.

    ``build_swap`` and ``simulate`` are the provider's: it owns the endpoint and the
    response shape. ``submit`` and ``status`` are the paper broadcaster's, because a live
    submit needs a signer this adapter deliberately does not have.
    """

    kind = "jupiter"
    mode: Literal["paper"] = "paper"
    live: bool = False

    def __init__(
        self,
        client: Any,
        *,
        max_quote_age_seconds: float = 60.0,
        broadcaster: PaperBroadcaster | None = None,
    ) -> None:
        self._client = client
        self._max_quote_age_seconds = max_quote_age_seconds
        self._broadcaster = broadcaster or PaperBroadcaster()

    async def quote(self, request: Any) -> Quote:
        return cast(Quote, await self._client.quote(request))

    async def build_swap(
        self, quote: Quote, *, user_public_key: str, slippage_bps: int | None = None
    ) -> SwapBuild:
        ensure_quote_fresh(quote, max_age_seconds=self._max_quote_age_seconds)
        ensure_quote_matches_payload(quote)
        ensure_slippage_within_quote(quote, slippage_bps)
        return cast(
            SwapBuild,
            await self._client.build_swap(
                quote, user_public_key=user_public_key, slippage_bps=slippage_bps
            ),
        )

    async def simulate(self, build: SwapBuild) -> SwapSimulation:
        return cast(SwapSimulation, await self._client.simulate(build))

    async def submit(self, build: SwapBuild, *, idempotency_key: str | None = None) -> SwapReceipt:
        """Simulate, then paper-fill. A failed simulation never produces a receipt."""
        simulation = await self.simulate(build)
        if not simulation.ok:
            raise SimulationFailed(
                simulation.detail or "the venue simulation failed",
                detail=simulation.code,
            )
        return self._broadcaster.submit(build, idempotency_key=idempotency_key)

    async def status(self, order_id: str) -> SwapStatus:
        return self._broadcaster.status(order_id)


__all__ = [
    "IdempotencyConflict",
    "JupiterVenue",
    "PaperBroadcaster",
    "QuoteExpired",
    "QuoteRouteDiverged",
    "QuoteSlippageWidened",
    "SimulationFailed",
    "SwapBuild",
    "SwapReceipt",
    "SwapRefused",
    "SwapSimulation",
    "SwapState",
    "SwapStatus",
    "VenueLifecycle",
    "ensure_quote_fresh",
    "ensure_quote_matches_payload",
    "ensure_slippage_within_quote",
]
