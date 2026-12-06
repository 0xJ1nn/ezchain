# SPDX-License-Identifier: AGPL-3.0-or-later
"""LI.FI venue contract: buy and full-size sell on Base against one recording.

The recording is ``/v1/quote`` captured on 2026-12-02 (100 USDC -> WETH, then the same WETH
amount sold back). LI.FI is the one aggregator that publishes its own ``toAmountMin``, so
the contract asserts that number rather than a derived floor, and that its fixed fee and its
gas estimate land in different fields.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx

from ezchain_adapters import DecimalsResolver, LifiClient
from ezchain_adapters.ratelimit import TokenBucket

from .conftest import FakeClock, quote_request

BASE_QUOTE = "https://li.quest/v1/quote"
USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
WETH = "0x4200000000000000000000000000000000000006"
TEN_18 = Decimal(10**18)
TEN_6 = Decimal(10**6)
BUY_OUT_RAW = "60092460552434128"
BUY_MIN_RAW = "59791998249671957"
SELL_OUT_RAW = "99560794"
SELL_MIN_RAW = "99062990"


@pytest.fixture
def lifi(clock: FakeClock, fast_limiter: TokenBucket, decimals: DecimalsResolver) -> Any:
    decimals.remember("base", WETH, 18)
    return LifiClient(decimals=decimals, limiter=fast_limiter, clock=clock, sleep=clock.sleep)


@respx.mock
async def test_buy_contract(lifi: LifiClient, load_fixture: Callable[[str], Any]) -> None:
    recorded = load_fixture("lifi_base_buy.json")
    route = respx.get(BASE_QUOTE).mock(return_value=httpx.Response(200, json=recorded))

    async with lifi as client:
        quote = await client.quote(quote_request(chain="base", token=WETH))

    estimate = recorded["estimate"]
    amount_out = Decimal(BUY_OUT_RAW) / TEN_18
    assert quote.side == "buy"
    assert quote.token_in == USDC and quote.token_out == WETH
    assert quote.amount_in == Decimal("100")
    assert quote.amount_out == amount_out
    assert quote.route == "Fly"
    assert quote.price == Decimal(estimate["fromAmountUSD"]) / amount_out
    assert quote.price_impact_pct == (
        Decimal(estimate["toAmountUSD"]) / Decimal(estimate["fromAmountUSD"]) - 1
    )
    # The fixed provider fee (0.25%) and the gas estimate are two different charges.
    fee_usd = sum((Decimal(cost["amountUSD"]) for cost in estimate["feeCosts"]), Decimal(0))
    gas_usd = sum((Decimal(cost["amountUSD"]) for cost in estimate["gasCosts"]), Decimal(0))
    assert quote.fee_usd == fee_usd > 0
    assert quote.network_fee_usd == gas_usd > 0
    assert quote.fee_usd != quote.network_fee_usd
    # LI.FI publishes its own minimum; it is used unchanged.
    assert quote.min_amount_out == Decimal(BUY_MIN_RAW) / TEN_18

    params = route.calls[0].request.url.params
    assert params["fromChain"] == "8453"
    assert params["fromToken"] == USDC
    assert params["slippage"] == "0.005"


@respx.mock
async def test_a_route_without_a_gas_estimate_reports_an_unknown_network_cost(
    lifi: LifiClient, load_fixture: Callable[[str], Any]
) -> None:
    """LI.FI omitting ``gasCosts`` is an unknown cost, not a free route."""
    recorded = load_fixture("lifi_base_buy.json")
    del recorded["estimate"]["gasCosts"]
    respx.get(BASE_QUOTE).mock(return_value=httpx.Response(200, json=recorded))

    async with lifi as client:
        quote = await client.quote(quote_request(chain="base", token=WETH))

    assert quote.network_fee_usd is None


@respx.mock
async def test_an_unreadable_gas_amount_is_unknown_not_zero(
    lifi: LifiClient, load_fixture: Callable[[str], Any]
) -> None:
    recorded = load_fixture("lifi_base_buy.json")
    recorded["estimate"]["gasCosts"][0]["amountUSD"] = None
    respx.get(BASE_QUOTE).mock(return_value=httpx.Response(200, json=recorded))

    async with lifi as client:
        quote = await client.quote(quote_request(chain="base", token=WETH))

    assert quote.network_fee_usd is None


@respx.mock
async def test_full_size_sell_contract(
    lifi: LifiClient, load_fixture: Callable[[str], Any]
) -> None:
    recorded = load_fixture("lifi_base_sell.json")
    route = respx.get(BASE_QUOTE).mock(return_value=httpx.Response(200, json=recorded))
    quantity = Decimal(BUY_OUT_RAW) / TEN_18

    async with lifi as client:
        quote = await client.quote(
            quote_request(chain="base", token=WETH, side="sell", quantity=str(quantity))
        )

    assert quote.side == "sell"
    assert quote.token_in == WETH and quote.token_out == USDC
    assert quote.amount_in == quantity
    assert quote.amount_out == Decimal(SELL_OUT_RAW) / TEN_6
    assert quote.route == "Nordstern Finance"
    assert quote.min_amount_out == Decimal(SELL_MIN_RAW) / TEN_6
    assert quote.fee_usd > 0
    assert quote.network_fee_usd is not None and quote.network_fee_usd > 0

    params = route.calls[0].request.url.params
    assert params["fromToken"] == WETH
    assert params["toToken"] == USDC
    assert params["fromAmount"] == BUY_OUT_RAW


@respx.mock
async def test_no_route_answers_without_a_quote(lifi: LifiClient) -> None:
    from ezchain_adapters import NotFound

    respx.get(BASE_QUOTE).mock(
        return_value=httpx.Response(200, json={"message": "No available quotes", "code": 1003})
    )

    async with lifi as client:
        with pytest.raises(NotFound):
            await client.quote(quote_request(chain="base", token=WETH))
