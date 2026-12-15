# SPDX-License-Identifier: AGPL-3.0-or-later
"""Jupiter's swap lifecycle: build, simulate, paper submit and status.

The quote half has its own suite. These tests replay one mainnet build recorded on
2026-12-02 (1 USDC -> SOL) and prove the four things the issue names: an expired quote is
refused before any request, a payload whose route or pair moved is refused, a failed
simulation never produces a fill, and the paper broadcaster fills at the quoted effective
price. ``jupiter_swap_clean_vector.json`` is a labelled test vector: the same recording with
``simulationError`` cleared, so the passing branch is reachable without a funded account.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx

from ezchain_adapters import JupiterClient
from ezchain_adapters.jupiter import ATA_RENT_LAMPORTS
from ezchain_adapters.ratelimit import TokenBucket
from ezchain_adapters.venue import (
    IdempotencyConflict,
    JupiterVenue,
    PaperBroadcaster,
    QuoteExpired,
    QuoteRouteDiverged,
    QuoteSlippageWidened,
    SimulationFailed,
    ensure_quote_matches_payload,
    ensure_slippage_within_quote,
)
from ezchain_core import Quote, SourceRef, quantize_money

from .conftest import FakeClock

LITE = "https://lite-api.jup.ag"
QUOTE_PATH = f"{LITE}/swap/v1/quote"
SWAP_PATH = f"{LITE}/swap/v1/swap"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SOL_MINT = "So11111111111111111111111111111111111111112"
WALLET = "1nc1nerator11111111111111111111111111111111"


#: The quote is stamped one second before the build, so a real-clock build sees a fresh
#: quote and the expiry test can move it out of its window deterministically. Read at call
#: time, not import time: a long gate imports this module an hour before it runs, and a
#: module-stamped quote would then be stale for every test in the file.
def _now() -> datetime:
    return datetime.now(UTC) - timedelta(seconds=1)


@pytest.fixture
def jupiter(clock: FakeClock, fast_limiter: TokenBucket) -> JupiterClient:
    return JupiterClient(limiter=fast_limiter, clock=clock, sleep=clock.sleep)


def _quote(load_fixture: Callable[[str], Any], *, observed_at: datetime | None = None) -> Quote:
    """Build the real Quote the adapter produces from the recorded quote payload."""
    return _quote_from(load_fixture("jupiter_quote_buy_2026-12-02.json"), observed_at=observed_at)


def _quote_from(payload: dict[str, Any], *, observed_at: datetime | None = None) -> Quote:
    return Quote(
        chain="solana",
        token_in=USDC_MINT,
        token_out=SOL_MINT,
        side="buy",
        amount_in=Decimal("1"),
        amount_out=Decimal(payload["outAmount"]) / Decimal(10**9),
        price=Decimal("1") / (Decimal(payload["outAmount"]) / Decimal(10**9)),
        price_impact_pct=Decimal(payload["priceImpactPct"]),
        fee_usd=Decimal(0),
        kind="jupiter",
        route="Phoenix",
        source=SourceRef("jupiter", "https://jup.ag", observed_at or _now()),
        raw=payload,
    )


@respx.mock
async def test_build_swap_returns_an_unsigned_transaction_and_the_simulation_verdict(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    swap = load_fixture("jupiter_swap_build.json")
    route = respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter)

    async with jupiter:
        quote = _quote(load_fixture)
        build = await venue.build_swap(quote, user_public_key=WALLET)

    assert build.transaction == swap["swapTransaction"]
    assert build.last_valid_block_height == swap["lastValidBlockHeight"]
    assert build.simulation_error is not None
    assert build.quote is quote
    assert venue.mode == "paper" and venue.live is False
    body = route.calls[0].request.content
    assert b"quoteResponse" in body
    assert quote.raw["routePlan"][0]["swapInfo"]["label"] == "Phoenix"


async def test_an_expired_quote_is_refused_before_any_request(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    venue = JupiterVenue(jupiter, max_quote_age_seconds=5)
    stale = replace(
        _quote(load_fixture),
        source=SourceRef("jupiter", "https://jup.ag", _now() - timedelta(seconds=30)),
    )

    async with jupiter:
        with pytest.raises(QuoteExpired) as raised:
            await venue.build_swap(stale, user_public_key=WALLET)

    assert raised.value.code == "QUOTE_EXPIRED"
    assert "time-to-live" in raised.value.message


async def test_a_future_dated_quote_is_a_clock_fault_not_a_fresh_one(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    venue = JupiterVenue(jupiter)
    future = replace(
        _quote(load_fixture),
        source=SourceRef("jupiter", "https://jup.ag", _now() + timedelta(seconds=30)),
    )

    async with jupiter:
        with pytest.raises(QuoteExpired) as raised:
            await venue.build_swap(future, user_public_key=WALLET)

    assert raised.value.code == "QUOTE_EXPIRED"


def test_a_route_that_moved_away_from_the_quote_is_refused(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("jupiter_quote_buy_2026-12-02.json")
    payload["routePlan"][0]["swapInfo"]["label"] = "Somewhere Else"
    quote = _quote_from(payload)

    with pytest.raises(QuoteRouteDiverged) as raised:
        ensure_quote_matches_payload(quote)

    assert raised.value.code == "QUOTE_ROUTE_DIVERGED"
    assert "route" in raised.value.message


def test_a_pair_that_moved_away_from_the_quote_is_refused(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("jupiter_quote_buy_2026-12-02.json")
    payload["outputMint"] = "SomeOtherMint111111111111111111111111111111"
    quote = _quote_from(payload)

    with pytest.raises(QuoteRouteDiverged):
        ensure_quote_matches_payload(quote)


def test_a_minimum_above_the_expected_output_is_refused(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("jupiter_quote_buy_2026-12-02.json")
    payload["otherAmountThreshold"] = str(int(payload["outAmount"]) + 1)
    quote = _quote_from(payload)

    with pytest.raises(QuoteRouteDiverged) as raised:
        ensure_quote_matches_payload(quote)

    assert "minimum" in raised.value.message


@respx.mock
async def test_a_failed_simulation_never_produces_a_fill(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    swap = load_fixture("jupiter_swap_build.json")
    respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter, broadcaster=PaperBroadcaster(clock=lambda: _now()))

    async with jupiter:
        build = await venue.build_swap(_quote(load_fixture), user_public_key=WALLET)
        simulation = await venue.simulate(build)
        with pytest.raises(SimulationFailed) as raised:
            await venue.submit(build)

    assert simulation.ok is False
    assert simulation.code == "SIMULATION_FAILED"
    assert raised.value.code == "SIMULATION_FAILED"
    assert (await venue.status("paper:anything")).state == "unknown"


@respx.mock
async def test_the_paper_broadcaster_fills_at_the_quoted_effective_price(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    swap = load_fixture("jupiter_swap_clean_vector.json")
    respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    filled_at = _now()
    venue = JupiterVenue(jupiter, broadcaster=PaperBroadcaster(clock=lambda: filled_at))

    async with jupiter:
        quote = _quote(load_fixture, observed_at=filled_at)
        build = await venue.build_swap(quote, user_public_key=WALLET)
        assert (await venue.simulate(build)).ok is True
        receipt = await venue.submit(build, idempotency_key="paper-order-1")
        status = await venue.status(receipt.order_id)

    assert receipt.mode == "paper"
    assert receipt.amount_in == quote.amount_in
    assert receipt.amount_out == quote.amount_out
    assert receipt.price == quote.price
    assert receipt.at == filled_at
    assert status.state == "confirmed"
    assert status.receipt == receipt


@respx.mock
async def test_a_looser_slippage_than_the_quote_is_refused_before_any_request(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    """The quote was priced at 50 bps; a build may not widen the floor to 100."""
    swap = load_fixture("jupiter_swap_clean_vector.json")
    route = respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter)

    async with jupiter:
        with pytest.raises(QuoteSlippageWidened) as raised:
            await venue.build_swap(_quote(load_fixture), user_public_key=WALLET, slippage_bps=100)

    assert raised.value.code == "QUOTE_SLIPPAGE_TOO_HIGH"
    assert route.called is False


@respx.mock
async def test_a_narrower_slippage_than_the_quote_is_allowed(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    swap = load_fixture("jupiter_swap_clean_vector.json")
    route = respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter)

    async with jupiter:
        quote = _quote(load_fixture)
        build = await venue.build_swap(quote, user_public_key=WALLET, slippage_bps=25)

    assert build.quote is quote
    assert b'"slippageBps":25' in route.calls[0].request.content


def test_a_quote_without_a_recorded_slippage_cannot_approve_a_widened_one(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("jupiter_quote_buy_2026-12-02.json")
    payload.pop("slippageBps")
    quote = _quote_from(payload)

    ensure_slippage_within_quote(quote, None)
    with pytest.raises(QuoteSlippageWidened) as raised:
        ensure_slippage_within_quote(quote, 50)
    assert raised.value.code == "QUOTE_SLIPPAGE_TOO_HIGH"


@respx.mock
async def test_a_key_reused_for_a_different_build_is_a_conflict_not_a_replay(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    """Same key, another order: the first receipt is not handed out for the second build."""
    swap = load_fixture("jupiter_swap_clean_vector.json")
    respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter, broadcaster=PaperBroadcaster(clock=lambda: _now()))

    async with jupiter:
        build = await venue.build_swap(_quote(load_fixture), user_public_key=WALLET)
        first = await venue.submit(build, idempotency_key="reused-key")
        other_quote = replace(build.quote, amount_out=build.quote.amount_out + Decimal("1"))
        other = replace(build, quote=other_quote)
        with pytest.raises(IdempotencyConflict) as raised:
            await venue.submit(other, idempotency_key="reused-key")
        status = await venue.status("reused-key")

    assert raised.value.code == "IDEMPOTENCY_CONFLICT"
    assert status.receipt == first


@respx.mock
async def test_a_paper_submit_is_idempotent(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    swap = load_fixture("jupiter_swap_clean_vector.json")
    respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter, broadcaster=PaperBroadcaster(clock=lambda: _now()))

    async with jupiter:
        build = await venue.build_swap(_quote(load_fixture), user_public_key=WALLET)
        first = await venue.submit(build, idempotency_key="same-order")
        second = await venue.submit(build, idempotency_key="same-order")

    assert first == second


@respx.mock
async def test_the_receipt_claims_the_ata_rent_and_the_priority_fee(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    """Fees and rent reconcile: every lamport the build reported is on the receipt.

    The build response measures ``createAtaTimeTaken`` only when it created the output
    token's account, so the rent-exempt minimum of that account is a cost of this fill.
    ``prioritizationFeeLamports`` is the other chain charge. Both are priced with the SOL
    price the venue's own quote implies (``swapUsdValue`` over the SOL leg).
    """
    swap = load_fixture("jupiter_swap_clean_vector.json")
    respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter, broadcaster=PaperBroadcaster(clock=lambda: _now()))

    async with jupiter:
        quote = _quote(load_fixture, observed_at=_now())
        build = await venue.build_swap(quote, user_public_key=WALLET)
        receipt = await venue.submit(build)

    rent = ATA_RENT_LAMPORTS
    priority = swap["prioritizationFeeLamports"]
    sol_usd = Decimal(quote.raw["swapUsdValue"]) / quote.amount_out
    assert build.rent_lamports == rent
    assert build.priority_fee_lamports == priority
    assert receipt.fee_usd == quote.fee_usd
    assert receipt.rent_lamports == rent
    assert receipt.priority_fee_lamports == priority
    assert receipt.network_fee_usd == quantize_money(
        Decimal(rent + priority) * sol_usd / Decimal(10**9), field="network_fee_usd"
    )


@respx.mock
async def test_an_unreported_ata_keeps_the_rent_unknown_not_zero(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    """A build that does not report creating an account says unknown, never free."""
    swap = load_fixture("jupiter_swap_clean_vector.json")
    swap.pop("createAtaTimeTaken")
    respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter, broadcaster=PaperBroadcaster(clock=lambda: _now()))

    async with jupiter:
        build = await venue.build_swap(_quote(load_fixture), user_public_key=WALLET)
        receipt = await venue.submit(build)

    assert build.rent_lamports is None
    assert receipt.rent_lamports is None
    assert receipt.network_fee_usd is None


@respx.mock
async def test_a_quote_without_a_sol_leg_cannot_price_the_lamport_cost(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    """The lamports are still claimed; only their USD price is unknown.

    The rent and priority fee are paid in SOL, and the quote prices SOL only when one leg
    is SOL. A pair with no SOL leg leaves the USD figure unknown rather than zero.
    """
    swap = load_fixture("jupiter_swap_clean_vector.json")
    respx.post(SWAP_PATH).mock(return_value=httpx.Response(200, json=swap))
    venue = JupiterVenue(jupiter, broadcaster=PaperBroadcaster(clock=lambda: _now()))

    other = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
    quote = _quote(load_fixture)
    quote = replace(quote, token_out=other, raw={**quote.raw, "outputMint": other})

    async with jupiter:
        build = await venue.build_swap(quote, user_public_key=WALLET)
        receipt = await venue.submit(build)

    assert build.rent_lamports == ATA_RENT_LAMPORTS
    assert receipt.priority_fee_lamports == swap["prioritizationFeeLamports"]
    assert receipt.network_fee_usd is None
