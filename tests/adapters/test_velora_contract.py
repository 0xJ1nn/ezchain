# SPDX-License-Identifier: AGPL-3.0-or-later
"""Velora venue contract: buy and full-size sell on Base against one recording.

The recording is ``/prices`` captured on 2026-12-02 (100 USDC -> WETH, then the same WETH
amount sold back) with the zero-fee partner request the adapter sends. Valora publishes no
minimum field on this path, so the contract asserts the floor is derived from the quote's
own slippage window, and that gas sits in ``network_fee_usd`` rather than the provider fee.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx

from ezchain_adapters import DecimalsResolver, VeloraClient
from ezchain_adapters.ratelimit import TokenBucket

from .conftest import FakeClock, quote_request

BASE_PRICES = "https://api.paraswap.io/prices"
USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
WETH = "0x4200000000000000000000000000000000000006"
TEN_18 = Decimal(10**18)
TEN_6 = Decimal(10**6)
BUY_OUT_RAW = "60195910730854184"
SELL_OUT_RAW = "99978174"


@pytest.fixture
def velora(clock: FakeClock, fast_limiter: TokenBucket, decimals: DecimalsResolver) -> Any:
    decimals.remember("base", WETH, 18)
    return VeloraClient(decimals=decimals, limiter=fast_limiter, clock=clock, sleep=clock.sleep)


@respx.mock
async def test_buy_contract(velora: VeloraClient, load_fixture: Callable[[str], Any]) -> None:
    recorded = load_fixture("velora_base_buy_2026-12-02.json")
    route = respx.get(BASE_PRICES).mock(return_value=httpx.Response(200, json=recorded))

    async with velora as client:
        quote = await client.quote(quote_request(chain="base", token=WETH))

    price_route = recorded["priceRoute"]
    amount_out = Decimal(BUY_OUT_RAW) / TEN_18
    assert quote.side == "buy"
    assert quote.token_in == USDC and quote.token_out == WETH
    assert quote.amount_in == Decimal("100")
    assert quote.amount_out == amount_out
    assert quote.route == "pancakeswapv3"
    assert quote.price_impact_pct == (
        Decimal(price_route["destUSD"]) / Decimal(price_route["srcUSD"]) - 1
    )
    # No residual partner fee on a zero-fee request; gas is the chain's cost and is its own
    # field.
    assert quote.fee_usd == Decimal(0)
    assert quote.network_fee_usd == Decimal(price_route["gasCostUSD"])
    assert quote.min_amount_out == amount_out * Decimal("0.995")

    params = route.calls[0].request.url.params
    assert params["srcToken"] == USDC
    assert params["destToken"] == WETH
    assert params["network"] == "8453"
    assert params["partnerFeeBps"] == "0"


@respx.mock
async def test_a_route_without_a_gas_price_reports_an_unknown_network_cost(
    velora: VeloraClient, load_fixture: Callable[[str], Any]
) -> None:
    """Velora omitting ``gasCostUSD`` is an unknown cost, not a free route."""
    recorded = load_fixture("velora_base_buy_2026-12-02.json")
    del recorded["priceRoute"]["gasCostUSD"]
    respx.get(BASE_PRICES).mock(return_value=httpx.Response(200, json=recorded))

    async with velora as client:
        quote = await client.quote(quote_request(chain="base", token=WETH))

    assert quote.network_fee_usd is None


@respx.mock
async def test_full_size_sell_contract(
    velora: VeloraClient, load_fixture: Callable[[str], Any]
) -> None:
    recorded = load_fixture("velora_base_sell.json")
    route = respx.get(BASE_PRICES).mock(return_value=httpx.Response(200, json=recorded))
    quantity = Decimal(BUY_OUT_RAW) / TEN_18

    async with velora as client:
        quote = await client.quote(
            quote_request(chain="base", token=WETH, side="sell", quantity=str(quantity))
        )

    price_route = recorded["priceRoute"]
    amount_out = Decimal(SELL_OUT_RAW) / TEN_6
    assert quote.side == "sell"
    assert quote.token_in == WETH and quote.token_out == USDC
    assert quote.amount_in == quantity
    assert quote.amount_out == amount_out
    assert quote.route == "pancakeswapv3"
    assert quote.fee_usd == Decimal(0)
    assert quote.network_fee_usd == Decimal(price_route["gasCostUSD"])
    assert quote.min_amount_out == amount_out * Decimal("0.995")

    params = route.calls[0].request.url.params
    assert params["srcToken"] == WETH
    assert params["destToken"] == USDC


@respx.mock
async def test_a_reached_impact_budget_is_a_refusal(velora: VeloraClient) -> None:
    from ezchain_adapters import NotFound

    payload = {"priceRoute": {"maxImpactReached": True}}
    respx.get(BASE_PRICES).mock(return_value=httpx.Response(200, json=payload))

    async with velora as client:
        with pytest.raises(NotFound):
            await client.quote(quote_request(chain="base", token=WETH))
