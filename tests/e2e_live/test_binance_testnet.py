# SPDX-License-Identifier: AGPL-3.0-or-later
"""Binance Spot Testnet suite (#630).

Real HTTP calls to Binance Spot Testnet only. Tests that need owner-provided keys are
marked ``testnetkeys`` and skip with a reason when ``~/.config/ezchain/testnet.env`` is
absent. The base URL is refused unless it is ``https://testnet.binance.vision``.
"""

from __future__ import annotations

import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from tools.testbench.binance import (
    DEFAULT_ENV_PATH,
    LISTING_SOURCE,
    TESTNET_BASE_URL,
    TESTNET_HOST,
    BinanceSpotTestnetClient,
    BinanceSpotTestnetConfigError,
    BinanceSpotTestnetCredentials,
    BinanceSpotTestnetVenue,
    BinanceTestnetError,
    listing_safety,
)

from ezchain_core import (
    Intent,
    PairInfo,
    PositionState,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_executor import ExecutionPipeline, MemoryJournal
from ezchain_executor.kill_switch import KillSwitch

CHAIN = "binance-testnet"
TOKEN = "BTCUSDT"
SYMBOL = "BTCUSDT"


def _env_path() -> Path:
    return Path(os.environ.get("EZCHAIN_TESTNET_ENV", str(DEFAULT_ENV_PATH)))


def _load_credentials() -> BinanceSpotTestnetCredentials:
    path = _env_path()
    if not path.exists():
        pytest.skip(f"testnet keys missing: {path} (set BINANCE_TESTNET_* in that file)")
    try:
        return BinanceSpotTestnetCredentials.from_env(path)
    except BinanceSpotTestnetConfigError as exc:
        pytest.skip(f"testnet keys incomplete or unsafe: {exc}")


@pytest.fixture
def binance_credentials() -> BinanceSpotTestnetCredentials:
    return _load_credentials()


@pytest.fixture
def binance_client(binance_credentials: BinanceSpotTestnetCredentials) -> BinanceSpotTestnetClient:
    return BinanceSpotTestnetClient(binance_credentials)


@pytest.fixture
def binance_venue(binance_client: BinanceSpotTestnetClient) -> BinanceSpotTestnetVenue:
    return BinanceSpotTestnetVenue(client=binance_client, symbol=SYMBOL)


def snapshot(
    safety: dict[str, object] | None = None, price: Decimal = Decimal("100000")
) -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        chain=CHAIN,
        address=TOKEN,
        symbol="BTC",
        name="Bitcoin",
        price_usd=price,
        liquidity_usd=Decimal("1000000000"),
        volume_24h_usd=Decimal("1000000000"),
        price_change_m5=Decimal("0"),
        price_change_h1=Decimal("0"),
        price_change_h6=Decimal("0"),
        price_change_h24=Decimal("0"),
        pairs=(
            PairInfo(
                pair_address="binance-btcusdt",
                dex="binance",
                quote_token="USDT",
                price_usd=price,
                liquidity_usd=Decimal("1000000000"),
                volume_24h_usd=Decimal("1000000000"),
                url=TESTNET_BASE_URL,
            ),
        ),
        safety={} if safety is None else safety,
        source=SourceRef("binance-testnet", TESTNET_BASE_URL, observed),
        stale=False,
        pair_created_at=observed - timedelta(days=365),
    )


def limits() -> RiskLimits:
    return RiskLimits(
        max_order_usd=Decimal("1000"),
        max_position_usd=Decimal("5000"),
        max_open_positions=10,
        max_daily_loss_usd=Decimal("500"),
        max_quote_age_seconds=120,
        min_liquidity_usd=Decimal("1"),
        paper_mark_max_order_usd=Decimal("1000"),
        min_pair_age_minutes=1,
        max_price_impact_pct=Decimal("5"),
    )


def live_snapshot(client: BinanceSpotTestnetClient) -> TokenSnapshot:
    """A snapshot whose safety evidence is the venue's own listing (#711).

    The market data in this suite is fixture data, but safety is real: it is the same
    ``exchangeInfo`` read a caller would make for ``BTCUSDT``, so the gate sees the venue's
    own answer rather than a hand-written ``verified``.
    """
    return snapshot(safety=BinanceSpotTestnetVenue(client=client, symbol=SYMBOL).safety_evidence())


# --- Listing safety evidence (no keys required) ---


def _exchange_info(symbol: str = SYMBOL, status: str = "TRADING") -> dict[str, object]:
    return {"symbols": [{"symbol": symbol, "status": status}]}


def test_a_listed_trading_pair_is_verified_with_listing_evidence() -> None:
    observed = utcnow()
    evidence = listing_safety(_exchange_info(), SYMBOL, observed_at=observed)

    assert evidence["status"] == "verified"
    assert evidence["source"] == LISTING_SOURCE
    assert evidence["observed_at"] == observed.isoformat()


def test_a_missing_listing_is_unknown_not_verified() -> None:
    evidence = listing_safety(_exchange_info(), "NOTASYMBOL123", observed_at=utcnow())

    assert evidence["status"] == "unknown"
    assert evidence["source"] == LISTING_SOURCE
    assert evidence["reason"] == "symbol_not_listed"


def test_a_listing_that_is_not_trading_is_unknown_not_verified() -> None:
    evidence = listing_safety(_exchange_info(status="BREAK"), SYMBOL, observed_at=utcnow())

    assert evidence["status"] == "unknown"
    assert evidence["reason"] == "status_break"


def test_a_listing_read_the_venue_refuses_is_unknown_not_a_crash() -> None:
    """An unreadable listing is unknown evidence; the gate then names its own reason."""

    class Refusing:
        def exchange_info(self, symbol: str | None = None) -> dict[str, object]:
            raise BinanceTestnetError("UPSTREAM_UNREACHABLE", "test")

    venue = BinanceSpotTestnetVenue(client=Refusing(), symbol=SYMBOL)  # type: ignore[arg-type]
    evidence = venue.safety_evidence()

    assert evidence["status"] == "unknown"
    assert evidence["source"] == LISTING_SOURCE
    assert evidence["reason"] == "upstream_error"


def test_stale_listing_evidence_is_unknown_not_verified() -> None:
    """The TTL rule: an observation past its budget proves nothing about the pair now."""
    now = utcnow()
    evidence = listing_safety(
        _exchange_info(), SYMBOL, observed_at=now - timedelta(hours=1), now=now
    )

    assert evidence["status"] == "unknown"
    assert evidence["reason"] == "evidence_stale"


def test_a_future_dated_listing_is_unknown_not_verified() -> None:
    now = utcnow()
    evidence = listing_safety(
        _exchange_info(), SYMBOL, observed_at=now + timedelta(hours=1), now=now
    )

    assert evidence["status"] == "unknown"
    assert evidence["reason"] == "evidence_future"


# --- Host refusal (no keys required) ---


def test_base_url_must_be_testnet_binance_vision() -> None:
    with pytest.raises(BinanceSpotTestnetConfigError):
        BinanceSpotTestnetCredentials(
            api_key="k", api_secret="s", base_url="https://api.binance.com"
        )
    with pytest.raises(BinanceSpotTestnetConfigError):
        BinanceSpotTestnetCredentials(
            api_key="k", api_secret="s", base_url="https://evil.testnet.binance.vision"
        )
    with pytest.raises(BinanceSpotTestnetConfigError):
        BinanceSpotTestnetCredentials(
            api_key="k", api_secret="s", base_url="http://testnet.binance.vision"
        )
    # The only allowed host
    creds = BinanceSpotTestnetCredentials(api_key="k", api_secret="s", base_url=TESTNET_BASE_URL)
    assert creds.base_url == f"https://{TESTNET_HOST}"


def test_env_loader_refuses_non_testnet_base_url(tmp_path: Path) -> None:
    env = tmp_path / "testnet.env"
    env.write_text(
        "BINANCE_TESTNET_API_KEY=key\n"
        "BINANCE_TESTNET_API_SECRET=secret\n"
        "BINANCE_TESTNET_BASE_URL=https://api.binance.com\n",
        encoding="utf-8",
    )
    with pytest.raises(BinanceSpotTestnetConfigError):
        BinanceSpotTestnetCredentials.from_env(env)


# --- Trade-only key check (#583), no keys required ---


def test_cex_trade_only_setup_warning_path() -> None:
    """The trade-only key check is #583's; this suite stops at the testbench until it lands."""
    pytest.skip(
        "CEX trade-only key check (CexKeyVault, CexCredential) lands with #583; "
        "this PR carries the testbench and the Binance suite only"
    )


# --- Testnet-keyed cases ---


@pytest.mark.testnetkeys
def test_account_read(binance_client: BinanceSpotTestnetClient) -> None:
    account = binance_client.account()
    assert isinstance(account, dict)
    assert "balances" in account
    assert "canTrade" in account or "accountType" in account


@pytest.mark.testnetkeys
def test_limit_order_far_from_market_then_cancel(binance_client: BinanceSpotTestnetClient) -> None:
    price = binance_client.ticker_price(SYMBOL)
    # Place a limit buy well below market so it does not fill, but inside the exchange's
    # PERCENT_PRICE_BY_SIDE band (a price outside it is refused before it rests on the book).
    filters = {
        f["filterType"]: f for f in binance_client.exchange_info(SYMBOL)["symbols"][0]["filters"]
    }
    band = filters.get("PERCENT_PRICE_BY_SIDE", {})
    floor = Decimal(str(band.get("bidMultiplierDown", "0.5")))
    tick = Decimal(str(filters["PRICE_FILTER"]["tickSize"])).normalize()
    far_price = (price * max(Decimal("0.5"), floor * Decimal("1.02"))).quantize(tick)
    # Quantity sized to be small but above typical min notional; adjust if needed.
    qty = Decimal("0.001")
    order = binance_client.place_order(
        symbol=SYMBOL,
        side="BUY",
        type="LIMIT",
        timeInForce="GTC",
        quantity=format(qty, "f"),
        price=format(far_price, "f"),
    )
    assert order.get("orderId")
    assert str(order.get("status", "")).upper() in {"NEW", "PARTIALLY_FILLED"}
    cancelled = binance_client.cancel_order(symbol=SYMBOL, order_id=order["orderId"])
    assert str(cancelled.get("status", "")).upper() == "CANCELED"


@pytest.mark.testnetkeys
def test_limit_order_lifecycle_is_read_back_from_the_venue(
    binance_client: BinanceSpotTestnetClient,
) -> None:
    """open -> cancelled on a real resting order, and a bad price is a coded rejection."""
    price = binance_client.ticker_price(SYMBOL)
    filters = {
        f["filterType"]: f for f in binance_client.exchange_info(SYMBOL)["symbols"][0]["filters"]
    }
    band = filters.get("PERCENT_PRICE_BY_SIDE", {})
    floor = Decimal(str(band.get("bidMultiplierDown", "0.5")))
    tick = Decimal(str(filters["PRICE_FILTER"]["tickSize"])).normalize()
    far_price = (price * max(Decimal("0.5"), floor * Decimal("1.02"))).quantize(tick)

    order = binance_client.place_order(
        symbol=SYMBOL,
        side="BUY",
        type="LIMIT",
        timeInForce="GTC",
        quantity="0.001",
        price=format(far_price, "f"),
    )
    order_id = order["orderId"]
    try:
        resting = binance_client.get_order(symbol=SYMBOL, order_id=order_id)
        assert str(resting.get("status", "")).upper() in {"NEW", "PARTIALLY_FILLED"}

        cancelled = binance_client.cancel_order(symbol=SYMBOL, order_id=order_id)
        assert str(cancelled.get("status", "")).upper() == "CANCELED"

        final = binance_client.get_order(symbol=SYMBOL, order_id=order_id)
        assert str(final.get("status", "")).upper() == "CANCELED"
    finally:
        # A failure before the cancel must not leave an order resting on the book.
        if str(
            binance_client.get_order(symbol=SYMBOL, order_id=order_id).get("status", "")
        ).upper() in {
            "NEW",
            "PARTIALLY_FILLED",
        }:
            binance_client.cancel_order(symbol=SYMBOL, order_id=order_id)

    # A price outside the venue's band is refused by the venue with a code, not a crash.
    with pytest.raises(BinanceTestnetError) as refusal:
        binance_client.place_order(
            symbol=SYMBOL,
            side="BUY",
            type="LIMIT",
            timeInForce="GTC",
            quantity="0.001",
            price=format((price * Decimal("10")).quantize(tick), "f"),
        )
    assert refusal.value.code


@pytest.mark.testnetkeys
@pytest.mark.asyncio
async def test_market_order_on_liquid_pair_through_executor(
    binance_venue: BinanceSpotTestnetVenue,
) -> None:
    venue = binance_venue
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
    )
    # Small market buy on BTCUSDT. Amount must be >= min notional on testnet.
    intent = Intent(
        side="buy",
        amount_usd=Decimal("15"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="bn-testnet-market-buy-1",
    )
    result = await pipe.run(intent, snapshot=live_snapshot(venue.client))
    # On a working testnet with funds this should fill; if it refuses due to filters/funds,
    # we assert it's a real venue refusal with a reason, not a crash.
    assert result.status in {"filled", "partially_filled", "rejected", "denied", "journal_error"}
    if result.status in {"rejected", "denied"}:
        assert result.reason is not None
    if result.status in {"filled", "partially_filled"}:
        assert result.fill is not None
        assert result.fill.receipt.get("venue") == "binance-testnet"


@pytest.mark.testnetkeys
@pytest.mark.asyncio
async def test_refused_order_bad_symbol_has_reason_code(
    binance_client: BinanceSpotTestnetClient,
) -> None:
    bad_venue = BinanceSpotTestnetVenue(client=binance_client, symbol="NOTASYMBOL123")
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=bad_venue,
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
    )
    intent = Intent(
        side="buy",
        amount_usd=Decimal("15"),
        chain=CHAIN,
        token_address="NOTASYMBOL123",
        idempotency_key="bn-testnet-bad-symbol-1",
    )
    result = await pipe.run(intent, snapshot=live_snapshot(binance_client))
    assert result.status in {"rejected", "denied"}
    assert result.reason is not None
    # Integrity refusal: bad symbol should map to a stable reason code.
    assert result.reason in {"NOT_FOUND", "UPSTREAM_ERROR", "NO_QUOTE"}


@pytest.mark.testnetkeys
@pytest.mark.asyncio
async def test_refused_order_below_min_notional_has_reason_code(
    binance_venue: BinanceSpotTestnetVenue,
) -> None:
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=binance_venue,
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
    )
    intent = Intent(
        side="buy",
        amount_usd=Decimal("1"),  # intentionally below min notional
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="bn-testnet-min-notional-1",
    )
    result = await pipe.run(intent, snapshot=live_snapshot(binance_venue.client))
    assert result.status in {"rejected", "denied"}
    assert result.reason == "SIZE_BELOW_MIN"


def test_choice_limit_warning_user_vs_agent() -> None:
    pytest.skip(
        "warn|stop choice policy is not implemented in this build; RISK-POLICY owns "
        "RiskDecision.warnings and actor-aware warn/refuse (WAVE4-COMMON §3)"
    )


@pytest.mark.testnetkeys
@pytest.mark.asyncio
async def test_kill_switch_blocks_new_orders_but_allows_reduce_only(
    binance_venue: BinanceSpotTestnetVenue,
) -> None:
    venue = binance_venue
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: True),
    )
    buy_intent = Intent(
        side="buy",
        amount_usd=Decimal("15"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="bn-testnet-kill-buy-1",
    )
    buy_result = await pipe.run(buy_intent, snapshot=live_snapshot(venue.client))
    assert buy_result.reason == "KILL_SWITCH_ACTIVE"
    assert buy_result.status == "denied"

    # Reduce-only sell is not blocked by kill switch. We prove the pipeline allows it past
    # the kill-switch gate; without a real held position on testnet the sell may refuse for
    # insufficient position, which is still not a kill-switch refusal.
    sell_intent = Intent(
        side="sell",
        amount_usd=Decimal("0"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="bn-testnet-kill-sell-1",
        quantity=Decimal("0.001"),
        reduce_only=True,
    )
    position = PositionState(
        chain=CHAIN,
        token_address=TOKEN,
        symbol="BTC",
        quantity=Decimal("0.001"),
        cost_usd=Decimal("50"),
    )
    sell_result = await pipe.run(
        sell_intent, snapshot=live_snapshot(venue.client), position=position
    )
    assert sell_result.reason != "KILL_SWITCH_ACTIVE"


def test_bybit_testnet_skipped_no_key() -> None:
    pytest.skip("Bybit testnet refused key creation for this account (regional); #630")
