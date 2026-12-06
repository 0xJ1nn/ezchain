# SPDX-License-Identifier: AGPL-3.0-or-later
"""KyberSwap venue contract: buy and full-size sell on Base against one recording.

The recording is ``/base/api/v1/routes`` captured on 2026-12-02 (100 USDC -> WETH, then the
same WETH amount sold back). The suite asserts the parts a fill depends on: route identity,
the receiver's minimum, price impact, the provider fee and the chain's own gas cost as
separate fields.

ADR-0056 records this as the per-chain contract ADR-0014 asks for; it promotes no chain,
because Base was already on the quote ladder and the evidence it adds is the fee split.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx

from ezchain_adapters import DecimalsResolver, KyberSwapClient
from ezchain_adapters.ratelimit import TokenBucket

from .conftest import FakeClock, quote_request

BASE_ROUTES = "https://aggregator-api.kyberswap.com/base/api/v1/routes"
USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
WETH = "0x4200000000000000000000000000000000000006"
TEN_18 = Decimal(10**18)
TEN_6 = Decimal(10**6)
BUY_OUT_RAW = "60204289064653056"
SELL_OUT_RAW = "99990322"


@pytest.fixture
def kyber(clock: FakeClock, fast_limiter: TokenBucket, decimals: DecimalsResolver) -> Any:
    decimals.remember("base", WETH, 18)
    return KyberSwapClient(decimals=decimals, limiter=fast_limiter, clock=clock, sleep=clock.sleep)


@respx.mock
async def test_buy_contract(kyber: KyberSwapClient, load_fixture: Callable[[str], Any]) -> None:
    recorded = load_fixture("kyberswap_base_buy_2026-12-02.json")
    route = respx.get(BASE_ROUTES).mock(return_value=httpx.Response(200, json=recorded))

    async with kyber as client:
        quote = await client.quote(quote_request(chain="base", token=WETH))

    summary = recorded["data"]["routeSummary"]
    amount_out = Decimal(BUY_OUT_RAW) / TEN_18
    assert quote.side == "buy"
    assert quote.token_in == USDC and quote.token_out == WETH
    assert quote.amount_in == Decimal("100")
    assert quote.amount_out == amount_out
    # Route identity: the exchanges the provider actually routed through.
    assert quote.route == "lunarbase"
    # Impact is derived from the provider's two USD legs; it publishes no impact field.
    assert quote.price_impact_pct == (
        Decimal(summary["amountOutUsd"]) / Decimal(summary["amountInUsd"]) - 1
    )
    assert quote.price == Decimal(summary["amountInUsd"]) / amount_out
    # Provider fee and network cost are separate, and this route carries no extra fee.
    assert quote.fee_usd == Decimal(0)
    assert quote.network_fee_usd == Decimal(summary["gasUsd"]) + Decimal(summary["l1FeeUsd"])
    # Minimum received at the quote's own slippage window.
    assert quote.min_amount_out == amount_out * Decimal("0.995")
    assert quote.source.name == "kyberswap"
    assert quote.raw == recorded

    params = route.calls[0].request.url.params
    assert params["tokenIn"] == USDC
    assert params["tokenOut"] == WETH
    assert params["amountIn"] == "100000000"


@respx.mock
async def test_full_size_sell_contract(
    kyber: KyberSwapClient, load_fixture: Callable[[str], Any]
) -> None:
    """The exit is quoted in the sell direction at the size the buy actually received."""
    recorded = load_fixture("kyberswap_base_sell.json")
    route = respx.get(BASE_ROUTES).mock(return_value=httpx.Response(200, json=recorded))
    quantity = Decimal(BUY_OUT_RAW) / TEN_18

    async with kyber as client:
        quote = await client.quote(
            quote_request(chain="base", token=WETH, side="sell", quantity=str(quantity))
        )

    summary = recorded["data"]["routeSummary"]
    amount_out = Decimal(SELL_OUT_RAW) / TEN_6
    assert quote.side == "sell"
    assert quote.token_in == WETH and quote.token_out == USDC
    assert quote.amount_in == quantity
    assert quote.amount_out == amount_out
    assert quote.route == "lunarbase"
    assert quote.fee_usd == Decimal(0)
    assert quote.network_fee_usd == Decimal(summary["gasUsd"]) + Decimal(summary["l1FeeUsd"])
    assert quote.min_amount_out == amount_out * Decimal("0.995")

    params = route.calls[0].request.url.params
    assert params["tokenIn"] == WETH
    assert params["tokenOut"] == USDC
    assert params["amountIn"] == BUY_OUT_RAW


@respx.mock
async def test_a_route_without_a_gas_price_reports_an_unknown_network_cost(
    kyber: KyberSwapClient, load_fixture: Callable[[str], Any]
) -> None:
    """A missing cost is unknown, never a zero that would understate the fill."""
    recorded = load_fixture("kyberswap_base_buy_2026-12-02.json")
    del recorded["data"]["routeSummary"]["gasUsd"]
    respx.get(BASE_ROUTES).mock(return_value=httpx.Response(200, json=recorded))

    async with kyber as client:
        quote = await client.quote(quote_request(chain="base", token=WETH))

    assert quote.network_fee_usd is None


@respx.mock
async def test_no_route_is_a_refusal_not_a_zero(
    kyber: KyberSwapClient,
) -> None:
    from ezchain_adapters import NotFound

    respx.get(BASE_ROUTES).mock(
        return_value=httpx.Response(
            200, json={"code": 4008, "message": "route not found", "data": {}}
        )
    )

    async with kyber as client:
        with pytest.raises(NotFound):
            await client.quote(quote_request(chain="base", token=WETH))
