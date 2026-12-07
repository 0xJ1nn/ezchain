# SPDX-License-Identifier: AGPL-3.0-or-later
"""Jupiter venue contract: a buy and a full-size sell, in paper and live-quote modes.

Paper mode is the default gate: the same two quote requests are replayed from recorded Lite
API answers under respx. Live-quote mode (``EZCHAIN_LIVE_QUOTE=1``) sends them to the live
mainnet Lite API and asserts the same contract. It only reads quotes; it never builds,
signs, submits or broadcasts a swap.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx

from ezchain_adapters import JupiterClient
from ezchain_adapters.jupiter import LITE_BASE, SOL_MINT, USDC_MINT
from ezchain_adapters.ratelimit import TokenBucket
from ezchain_adapters.venue import QuoteExpired, ensure_quote_fresh
from ezchain_core import Quote

from .conftest import FakeClock

TOKEN_SEARCH = f"{LITE_BASE}/tokens/v2/search"
QUOTE = f"{LITE_BASE}/swap/v1/quote"
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
LIVE = os.environ.get("EZCHAIN_LIVE_QUOTE") == "1"
requires_live_quote = pytest.mark.skipif(
    not LIVE, reason="live Jupiter quote run; set EZCHAIN_LIVE_QUOTE=1"
)


def _assert_quote_contract(quote: Quote, *, side: str, token_in: str, token_out: str) -> None:
    """What every Jupiter quote promises, whatever the transport."""
    assert quote.chain == "solana"
    assert quote.side == side
    assert quote.token_in == token_in
    assert quote.token_out == token_out
    assert quote.amount_in > 0 and quote.amount_out > 0 and quote.price > 0
    assert quote.route and quote.route.strip()
    assert quote.min_amount_out is not None
    assert 0 < quote.min_amount_out <= quote.amount_out
    assert quote.fee_usd >= 0
    assert quote.source.name == "jupiter"
    assert quote.raw["inputMint"] == token_in
    assert quote.raw["outputMint"] == token_out


@pytest.fixture
def jupiter(clock: FakeClock, fast_limiter: TokenBucket) -> JupiterClient:
    return JupiterClient(limiter=fast_limiter, clock=clock, sleep=clock.sleep)


@respx.mock
async def test_paper_buy_contract(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    respx.get(QUOTE).mock(
        return_value=httpx.Response(200, json=load_fixture("jupiter_quote_buy_2026-12-02.json"))
    )
    async with jupiter as client:
        quote, in_decimals, out_decimals = await client.quote_paper(
            token_address=SOL_MINT, side="buy", amount_usd=Decimal(1)
        )

    assert (in_decimals, out_decimals) == (6, 9)
    _assert_quote_contract(quote, side="buy", token_in=USDC_MINT, token_out=SOL_MINT)


@respx.mock
async def test_paper_full_size_sell_contract(
    jupiter: JupiterClient, load_fixture: Callable[[str], Any]
) -> None:
    respx.get(TOKEN_SEARCH).mock(
        return_value=httpx.Response(200, json=load_fixture("jupiter_token_search.json"))
    )
    respx.get(QUOTE).mock(
        return_value=httpx.Response(200, json=load_fixture("jupiter_quote_sell.json"))
    )
    async with jupiter as client:
        quote, in_decimals, out_decimals = await client.quote_paper(
            token_address=BONK,
            side="sell",
            amount_usd=Decimal(1),
            quantity=Decimal("100000"),
        )

    assert (in_decimals, out_decimals) == (5, 6)
    _assert_quote_contract(quote, side="sell", token_in=BONK, token_out=USDC_MINT)


@requires_live_quote
async def test_live_buy_contract() -> None:
    async with JupiterClient() as client:
        quote, in_decimals, out_decimals = await client.quote_paper(
            token_address=SOL_MINT, side="buy", amount_usd=Decimal(1)
        )

    assert (in_decimals, out_decimals) == (6, 9)
    _assert_quote_contract(quote, side="buy", token_in=USDC_MINT, token_out=SOL_MINT)


@requires_live_quote
async def test_live_full_size_sell_contract() -> None:
    async with JupiterClient() as client:
        quote, in_decimals, out_decimals = await client.quote_paper(
            token_address=SOL_MINT,
            side="sell",
            amount_usd=Decimal(1),
            quantity=Decimal("0.01"),
        )

    assert (in_decimals, out_decimals) == (9, 6)
    _assert_quote_contract(quote, side="sell", token_in=SOL_MINT, token_out=USDC_MINT)


@requires_live_quote
async def test_a_live_quote_past_its_ttl_is_refused_with_a_reason_code() -> None:
    async with JupiterClient() as client:
        quote, _, _ = await client.quote_paper(
            token_address=SOL_MINT, side="buy", amount_usd=Decimal(1)
        )

    later = quote.source.observed_at + timedelta(seconds=61)
    with pytest.raises(QuoteExpired) as raised:
        ensure_quote_fresh(quote, max_age_seconds=60, now=later)
    assert raised.value.code == "QUOTE_EXPIRED"
