# SPDX-License-Identifier: AGPL-3.0-or-later
"""Token safety is a choice check: a person is warned, automation is refused.

The market feed carries a safety verdict on every snapshot. Only positive ``verified``
evidence passes without a finding; missing, unknown and flagged all mean the feed has not
proven the token safe. Owner decision 3 names honeypot and rug signals as a choice check,
so the person sees one warning and may proceed, while an agent, strategy or plugin is held
at the limit. A sell is never affected, because an exit must always remain possible.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from ezchain_core import (
    OrderRequest,
    PairInfo,
    Quote,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    classify_reasons,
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
):
    return evaluate_order(
        request=make_request(side, reduce_only=reduce_only),
        snapshot=make_snapshot(safety),
        quote=make_quote(side),
        current_position_value_usd=Decimal(held_usd),
        open_positions=1 if Decimal(held_usd) > 0 else 0,
        daily_realized_pnl_usd=Decimal(0),
        limits=RiskLimits(min_liquidity_usd=Decimal("10000")),
    )


def test_a_required_stop_is_reachable_through_the_order_gate() -> None:
    """A deployment that requires a stop must reach MISSING_STOP from the real order path."""
    limits = RiskLimits(min_liquidity_usd=Decimal("10000"), require_stop=True)

    def codes(stop_loss_pct: Decimal | None) -> set[str]:
        request = replace(make_request("buy"), stop_loss_pct=stop_loss_pct)
        _allowed, reasons = evaluate_order(
            request=request,
            snapshot=make_snapshot(None),
            quote=make_quote("buy"),
            current_position_value_usd=Decimal(0),
            open_positions=0,
            daily_realized_pnl_usd=Decimal(0),
            limits=limits,
        )
        return {reason.code for reason in reasons}

    assert "MISSING_STOP" in codes(None)
    assert "MISSING_STOP" not in codes(Decimal("0.05"))


@pytest.mark.parametrize(
    "safety",
    [
        pytest.param(None, id="missing"),
        pytest.param({"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}, id="unknown"),
        pytest.param({"status": "flagged", "reason": "SELLS_BLOCKED"}, id="flagged"),
    ],
)
def test_the_gate_names_an_unverified_buy(safety: dict[str, object] | None) -> None:
    _allowed, reasons = evaluate(safety=safety)

    assert "SAFETY_UNVERIFIED" in {reason.code for reason in reasons}


@pytest.mark.parametrize(
    "safety",
    [
        pytest.param(None, id="missing"),
        pytest.param({"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}, id="unknown"),
        pytest.param({"status": "flagged", "reason": "SELLS_BLOCKED"}, id="flagged"),
    ],
)
def test_a_person_is_warned_and_allowed_to_buy(safety: dict[str, object] | None) -> None:
    _allowed, reasons = evaluate(safety=safety)
    decision = classify_reasons(reasons, automated=False)

    assert decision.allowed is True
    assert [reason.code for reason in decision.warnings] == ["SAFETY_UNVERIFIED"]
    assert decision.reasons == ()


@pytest.mark.parametrize(
    "safety",
    [
        pytest.param(None, id="missing"),
        pytest.param({"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}, id="unknown"),
        pytest.param({"status": "flagged", "reason": "SELLS_BLOCKED"}, id="flagged"),
    ],
)
def test_automation_is_refused_the_same_buy(safety: dict[str, object] | None) -> None:
    _allowed, reasons = evaluate(safety=safety)
    decision = classify_reasons(reasons, automated=True)

    assert decision.allowed is False
    assert [reason.code for reason in decision.reasons] == ["SAFETY_UNVERIFIED"]
    assert decision.warnings == ()


def test_a_verified_token_is_allowed_without_a_warning() -> None:
    _allowed, reasons = evaluate(safety={"status": "verified", "reason": "SCREENED"})
    decision = classify_reasons(reasons, automated=True)

    assert decision.allowed is True, decision.reasons
    assert "SAFETY_UNVERIFIED" not in {
        reason.code for reason in decision.reasons + decision.warnings
    }


def test_a_flagged_token_does_not_block_an_exit() -> None:
    allowed, reasons = evaluate(side="sell", safety={"status": "flagged"}, held_usd="100")

    assert allowed is True, reasons
    assert "SAFETY_UNVERIFIED" not in {reason.code for reason in reasons}


def test_a_flagged_token_does_not_block_a_reduce_only_exit() -> None:
    allowed, reasons = evaluate(
        side="sell", safety={"status": "flagged"}, reduce_only=True, held_usd="100"
    )

    assert allowed is True, reasons
