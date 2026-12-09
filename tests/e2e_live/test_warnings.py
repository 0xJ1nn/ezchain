# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choice checks warn where the person acts; the agent is still refused.

The pure gate stays fail closed. ``classify_reasons`` is the one place that applies
owner decision 3: a person passes a choice warning with the normal hold, automation is
refused at the same limit, and an integrity finding refuses everyone.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from ezchain_core import (
    ChoicePolicy,
    NamedChoiceFacts,
    OrderRequest,
    PairInfo,
    Quote,
    RiskLimits,
    RiskReason,
    SourceRef,
    TokenSnapshot,
    classify_reasons,
    named_choice_reasons,
    reason,
    utcnow,
)
from ezchain_core.risk import evaluate_order

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111"

# Owner decision 3 names these choices. Each one has a taxonomy row and a check in
# ``named_choice_reasons``; a threshold that is not configured emits nothing.
NAMED_CHOICE_CODES = (
    "CONCENTRATION_LIMIT",
    "SINGLE_ASSET_SHARE",
    "PRIORITY_FEE_BOUND",
    "HONEYPOT_RUG_RISK",
    "NEW_OR_ILLIQUID_TOKEN",
    "HIGH_RISK_TAGS",
    "MISSING_STOP",
    "UNUSUAL_HOURS",
)


@pytest.mark.parametrize("code", NAMED_CHOICE_CODES)
def test_every_named_choice_has_a_choice_code(code: str) -> None:
    spec = reason(code)
    assert spec.code == code
    assert spec.check_kind == "choice"
    assert spec.message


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


def test_a_person_may_pass_a_size_warning_with_the_normal_hold() -> None:
    decision = classify_reasons(
        [RiskReason("SIZE_ABOVE_MAX", detail={"limit": Decimal("100")})],
        automated=False,
    )

    assert decision.allowed is True
    assert tuple(str(item) for item in decision.warnings) == ("SIZE_ABOVE_MAX",)
    assert decision.reasons == ()


def test_an_agent_is_refused_at_the_same_limit() -> None:
    decision = classify_reasons(
        [RiskReason("SIZE_ABOVE_MAX", detail={"limit": Decimal("100")})],
        automated=True,
    )

    assert decision.allowed is False
    assert tuple(str(item) for item in decision.reasons) == ("SIZE_ABOVE_MAX",)
    assert decision.warnings == ()


def test_a_person_can_tighten_a_limit_to_stop() -> None:
    policy = ChoicePolicy(overrides={"SIZE_ABOVE_MAX": "stop"})
    finding = RiskReason("SIZE_ABOVE_MAX")

    assert policy.mode_for("SIZE_ABOVE_MAX", automated=False) == "stop"
    assert policy.mode_for("DAILY_LOSS_LIMIT", automated=False) == "warn"
    assert policy.mode_for("DAILY_LOSS_LIMIT", automated=True) == "stop"
    assert classify_reasons([finding], automated=False, policy=policy).allowed is False


def test_an_unknown_code_is_integrity_and_refuses_a_person() -> None:
    decision = classify_reasons([RiskReason("QUOTE_STALE")], automated=False)

    assert decision.allowed is False
    assert tuple(str(item) for item in decision.reasons) == ("QUOTE_STALE",)


def named_limits() -> RiskLimits:
    return RiskLimits(
        max_concentration_pct=Decimal("0.10"),
        max_single_asset_pct=Decimal("0.05"),
        max_priority_fee_usd=Decimal("2"),
        new_token_min_age_minutes=60,
        new_token_min_liquidity_usd=Decimal("50000"),
        require_stop=True,
        allowed_hours=(9, 17),
    )


def test_each_named_choice_emits_its_own_code() -> None:
    facts = NamedChoiceFacts(
        concentration_pct=Decimal("0.11"),
        single_asset_pct=Decimal("0.06"),
        priority_fee_usd=Decimal("3"),
        honeypot_rug_signal=True,
        pair_age_minutes=30,
        liquidity_usd=Decimal("1000"),
        high_risk_tags=("honeypot",),
        has_stop=False,
        hour=22,
    )

    codes = tuple(str(item) for item in named_choice_reasons(facts, named_limits()))

    assert codes == NAMED_CHOICE_CODES


def test_an_unknown_fact_never_warns() -> None:
    # Every fact unknown, every threshold configured: nothing is proven, so nothing warns.
    assert named_choice_reasons(NamedChoiceFacts(hour=None), named_limits()) == []


def test_an_unconfigured_threshold_never_warns() -> None:
    facts = NamedChoiceFacts(concentration_pct=Decimal("1"), priority_fee_usd=Decimal("99"))

    assert named_choice_reasons(facts, RiskLimits()) == []


def test_the_order_gate_warns_the_named_choices_it_can_prove() -> None:
    request = OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        amount_usd=Decimal("100"),
        idempotency_key="warn-named",
    )
    allowed, reasons = evaluate_order(
        request=request,
        snapshot=snapshot(),
        quote=None,
        current_position_value_usd=Decimal("900"),
        open_positions=0,
        daily_realized_pnl_usd=Decimal("0"),
        limits=replace(
            limits(),
            max_concentration_pct=Decimal("0.10"),
            max_single_asset_pct=Decimal("0.05"),
        ),
        equity_usd=Decimal("1000"),
    )

    codes = {str(item) for item in reasons}
    assert allowed is False
    assert {"CONCENTRATION_LIMIT", "SINGLE_ASSET_SHARE"} <= codes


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


def test_the_warning_is_shown_where_the_person_acts() -> None:
    pytest.skip(
        "the ticket and approval-card placement is #609; this branch carries the codes, "
        "the policy and the API warning payload"
    )
