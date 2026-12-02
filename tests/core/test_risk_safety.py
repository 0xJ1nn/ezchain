"""The token-safety gate: unproven evidence denies new risk, exits still settle.

The market feed carries a safety verdict on every snapshot. Only positive ``verified``
evidence may open a position; a missing, unknown or flagged verdict means the software
cannot prove the token is safe, so a buy is refused (CONTRACT I3). A sell is never blocked,
because an exit must remain possible whatever the token's standing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from ezchain_core import (
    OrderRequest,
    PairInfo,
    Quote,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    evaluate_order,
    utcnow,
)

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"


def make_snapshot(safety: dict[str, object] | None) -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        chain=CHAIN,
        address=TOKEN,
        symbol="TEST",
        name="Test",
        price_usd=Decimal("2"),
        liquidity_usd=Decimal("500000"),
        volume_24h_usd=Decimal("1000000"),
        price_change_m5=Decimal(0),
        price_change_h1=Decimal(1),
        price_change_h6=Decimal(2),
        price_change_h24=Decimal(3),
        pairs=(
            PairInfo(
                pair_address="0xpair",
                dex="uniswap",
                quote_token="USDC",
                price_usd=Decimal("2"),
                liquidity_usd=Decimal("500000"),
                volume_24h_usd=Decimal("100000"),
                url=None,
            ),
        ),
        safety={} if safety is None else safety,
        source=SourceRef("dexscreener", "https://dexscreener.com", observed),
        pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
    )


def make_quote(side: str) -> Quote:
    observed = utcnow()
    return Quote(
        chain=CHAIN,
        token_in=TOKEN if side == "sell" else "USDC",
        token_out="USDC" if side == "sell" else TOKEN,
        side="sell" if side == "sell" else "buy",
        amount_in=Decimal("10"),
        amount_out=Decimal("20"),
        price=Decimal("2"),
        price_impact_pct=Decimal("0.001"),
        fee_usd=Decimal(0),
        kind="paper_mark",
        route=None,
        source=SourceRef("dexscreener", "https://dexscreener.com", observed),
    )


def make_request(side: str, *, reduce_only: bool = False) -> OrderRequest:
    return OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side="sell" if side == "sell" else "buy",
        amount_usd=Decimal("10"),
        idempotency_key="safety-key-1",
        quantity=Decimal("10") if side == "sell" else None,
        reduce_only=reduce_only,
    )


def evaluate(
    *,
    side: str = "buy",
    safety: dict[str, object] | None = None,
    reduce_only: bool = False,
    held_usd: str = "0",
) -> tuple[bool, tuple[str, ...]]:
    allowed, reasons = evaluate_order(
        request=make_request(side, reduce_only=reduce_only),
        snapshot=make_snapshot(safety),
        quote=make_quote(side),
        current_position_value_usd=Decimal(held_usd),
        open_positions=1 if Decimal(held_usd) > 0 else 0,
        daily_realized_pnl_usd=Decimal(0),
        limits=RiskLimits(min_liquidity_usd=Decimal("10000")),
    )
    return allowed, tuple(reason.code for reason in reasons)


@pytest.mark.parametrize(
    "safety",
    [
        pytest.param(None, id="missing"),
        pytest.param({"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}, id="unknown"),
        pytest.param({"status": "flagged", "reason": "SELLS_BLOCKED"}, id="flagged"),
    ],
)
def test_a_buy_without_verified_safety_is_refused(safety: dict[str, object] | None) -> None:
    allowed, reasons = evaluate(safety=safety)

    assert allowed is False
    assert "SAFETY_UNVERIFIED" in reasons


def test_a_verified_token_is_allowed() -> None:
    allowed, reasons = evaluate(safety={"status": "verified", "reason": "SCREENED"})

    assert allowed is True, reasons
    assert "SAFETY_UNVERIFIED" not in reasons


def test_a_flagged_token_does_not_block_an_exit() -> None:
    allowed, reasons = evaluate(side="sell", safety={"status": "flagged"}, held_usd="100")

    assert allowed is True, reasons
    assert "SAFETY_UNVERIFIED" not in reasons


def test_a_flagged_token_does_not_block_a_reduce_only_exit() -> None:
    allowed, reasons = evaluate(
        side="sell", safety={"status": "flagged"}, reduce_only=True, held_usd="100"
    )

    assert allowed is True, reasons
