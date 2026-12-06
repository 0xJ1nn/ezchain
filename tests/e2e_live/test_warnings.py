# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choice checks warn where the person acts; the agent is still refused.

Code that exists today is pinned here. Behaviour the RISK-POLICY field has not shipped
is marked as an expected failure or skipped with the owning field named, never reported
as a pass.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from ezchain_core import (
    OrderRequest,
    PairInfo,
    Quote,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_core.reason_codes import reason
from ezchain_core.risk import evaluate_order

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"

EXISTING_CHOICE_CODES = (
    "SIZE_ABOVE_MAX",
    "DAILY_LOSS_LIMIT",
    "LIQUIDITY_TOO_LOW",
    "QUOTE_SLIPPAGE_TOO_HIGH",
)

# Owner decision 3 names these choices. They have no code in the taxonomy yet, so no
# warning can be translated or tested by code until RISK-POLICY adds one.
MISSING_CHOICE_CODES = (
    "concentration limit",
    "single-asset share",
    "priority-fee bound",
    "honeypot and rug signals",
    "new or illiquid token",
    "high-risk tags",
    "missing stop",
    "unusual hours",
)


@pytest.mark.parametrize("code", EXISTING_CHOICE_CODES)
def test_choice_code_is_registered_and_readable(code: str) -> None:
    spec = reason(code)
    assert spec.code == code
    assert spec.message


@pytest.mark.parametrize("choice", MISSING_CHOICE_CODES)
def test_every_named_choice_has_a_code(choice: str) -> None:
    pytest.skip(f"{choice} has no reason code in this build; RISK-POLICY owns the taxonomy")


def limits() -> RiskLimits:
    return RiskLimits(
        max_order_usd=Decimal("100"),
        max_position_usd=Decimal("2500"),
        max_open_positions=10,
        max_daily_loss_usd=Decimal("500"),
        max_quote_age_seconds=60,
        min_liquidity_usd=Decimal("10000"),
        paper_mark_max_order_usd=Decimal("250"),
        min_pair_age_minutes=10,
        max_price_impact_pct=Decimal("0.5"),
    )


def snapshot() -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        safety={"status": "verified", "reason": "TEST_ONLY"},
        chain=CHAIN,
        address=TOKEN,
        symbol="TEST",
        name="Test",
        price_usd=Decimal("2"),
        liquidity_usd=Decimal("500000"),
        volume_24h_usd=Decimal("1000000"),
        price_change_m5=Decimal("0"),
        price_change_h1=Decimal("1"),
        price_change_h6=Decimal("0"),
        price_change_h24=Decimal("0"),
        pairs=(
            PairInfo(
                pair_address="pair-1",
                dex="raydium",
                quote_token="USDC",
                price_usd=Decimal("2"),
                liquidity_usd=Decimal("500000"),
                volume_24h_usd=Decimal("1000000"),
                url=None,
            ),
        ),
        source=SourceRef("dexscreener", None, observed),
        stale=False,
        pair_created_at=observed - timedelta(days=1),
    )


@pytest.mark.xfail(
    strict=True,
    reason="SIZE_ABOVE_MAX is a hard refusal today; RISK-POLICY owns the warn|stop policy",
)
def test_a_person_may_pass_a_size_warning_with_the_normal_hold() -> None:
    request = OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        amount_usd=Decimal("200"),
        idempotency_key="warn-size",
    )

    allowed, reasons = evaluate_order(
        request=request,
        snapshot=snapshot(),
        quote=None,
        current_position_value_usd=Decimal("0"),
        open_positions=0,
        daily_realized_pnl_usd=Decimal("0"),
        limits=limits(),
    )

    assert allowed is True
    assert any(item.code in {"SIZE_ABOVE_MAX", "ORDER_LIMIT"} for item in reasons)


def test_a_reduce_only_exit_is_not_blocked_by_an_entry_gate() -> None:
    request = OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side="sell",
        amount_usd=Decimal("0"),
        quantity=Decimal("10"),
        reduce_only=True,
        idempotency_key="warn-exit",
    )
    quote = Quote(
        chain=CHAIN,
        token_in=TOKEN,
        token_out="USDC",
        side="sell",
        amount_in=Decimal("10"),
        amount_out=Decimal("20"),
        price=Decimal("2"),
        price_impact_pct=None,
        fee_usd=Decimal("1"),
        kind="paper_mark",
        route="bench",
        source=SourceRef("bench", None, utcnow()),
    )

    allowed, reasons = evaluate_order(
        request=request,
        snapshot=replace(snapshot(), stale=True),
        quote=quote,
        current_position_value_usd=Decimal("20"),
        open_positions=1,
        daily_realized_pnl_usd=Decimal("-600"),
        limits=limits(),
    )

    assert allowed is True
    assert "SNAPSHOT_STALE" not in tuple(reasons)
    assert "DAILY_LOSS_LIMIT" not in tuple(reasons)


def test_no_warning_setting_is_exposed_yet() -> None:
    pytest.skip(
        "no warn|stop setting exists in config or the API; RISK-POLICY owns the setting "
        "and the UI that shows the reason"
    )


def test_agent_and_plugin_orders_are_refused_at_the_same_limit() -> None:
    pytest.skip(
        "the executor has no actor-aware choice policy; RISK-POLICY owns the refusal "
        "and AGENT owns the mode that supplies the actor"
    )


def test_the_warning_is_shown_where_the_person_acts() -> None:
    pytest.skip(
        "apps/web has no warning component wired to a choice code; RISK-POLICY owns "
        "the component and WEB owns the placement"
    )
