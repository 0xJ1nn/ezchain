# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choice findings warn for a person and refuse for automation.

Decision 3 does not relax an integrity gate. These tests pin the split: the pure gate
still produces the same reason codes, and one classifier decides whether each finding
refuses or warns based on who is asking and on the per-limit setting.
"""

from __future__ import annotations

from decimal import Decimal

from ezchain_core import (
    CHOICE_REASON_CODES,
    ChoicePolicy,
    OrderRequest,
    Quote,
    RiskLimits,
    RiskReason,
    SourceRef,
    TokenSnapshot,
    classify_reasons,
    evaluate_order,
    message_for,
    reason,
    utcnow,
)


def test_choice_codes_are_the_only_passable_findings() -> None:
    expected = {
        "ORDER_LIMIT",
        "SIZE_BELOW_MIN",
        "SIZE_ABOVE_MAX",
        "POSITION_LIMIT",
        "MAX_OPEN_POSITIONS",
        "DAILY_LOSS_LIMIT",
        "PRICE_IMPACT_TOO_HIGH",
        "LIQUIDITY_TOO_LOW",
        "PAIR_TOO_YOUNG",
        "SAFETY_FLAGGED",
        "SAFETY_UNKNOWN",
        "SAFETY_CHECK_DEFERRED",
        "SAFETY_UNVERIFIED",
        # #603: the trader-audit choice thresholds.
        "CONCENTRATION_LIMIT",
        "HIGH_RISK_TAGS",
        "HONEYPOT_RUG_RISK",
        "MISSING_STOP",
        "NEW_OR_ILLIQUID_TOKEN",
        "PRIORITY_FEE_BOUND",
        "SINGLE_ASSET_SHARE",
        "UNUSUAL_HOURS",
    }
    assert set(CHOICE_REASON_CODES) == expected
    for code in expected:
        assert reason(code).check_kind == "choice"


def test_integrity_codes_are_not_classified_as_choice() -> None:
    for code in ("PRICE_UNKNOWN", "QUOTE_STALE", "KILL_SWITCH_ARMED", "EQUITY_UNKNOWN"):
        assert code not in CHOICE_REASON_CODES
        assert reason(code).check_kind == "integrity"


def test_a_person_warns_and_proceeds_on_a_choice_finding() -> None:
    finding = RiskReason("SIZE_ABOVE_MAX", detail={"limit": "100", "value": "250"})
    decision = classify_reasons([finding], automated=False)

    assert decision.allowed is True
    assert decision.reasons == ()
    assert decision.warnings == (finding,)
    assert decision.to_dict()["warnings"][0]["code"] == "SIZE_ABOVE_MAX"


def test_automation_refuses_the_same_finding() -> None:
    finding = RiskReason("SIZE_ABOVE_MAX")
    decision = classify_reasons([finding], automated=True)

    assert decision.allowed is False
    assert decision.reasons == (finding,)
    assert decision.warnings == ()


def test_a_person_can_tighten_one_limit_to_stop() -> None:
    policy = ChoicePolicy(overrides={"SIZE_ABOVE_MAX": "stop"})
    decision = classify_reasons(
        [RiskReason("SIZE_ABOVE_MAX"), RiskReason("PAIR_TOO_YOUNG")],
        automated=False,
        policy=policy,
    )

    assert decision.allowed is False
    assert [str(item) for item in decision.reasons] == ["SIZE_ABOVE_MAX"]
    assert decision.warnings == ()


def test_an_integrity_finding_always_refuses() -> None:
    finding = RiskReason("QUOTE_STALE")
    for automated in (False, True):
        decision = classify_reasons([finding], automated=automated)
        assert decision.allowed is False
        assert decision.reasons == (finding,)


def test_an_unknown_code_is_integrity() -> None:
    decision = classify_reasons([RiskReason("A_NEW_INTEGRITY_CHECK")], automated=False)

    assert decision.allowed is False
    assert [str(item) for item in decision.reasons] == ["A_NEW_INTEGRITY_CHECK"]


def test_a_safety_finding_warns_the_person_and_refuses_automation() -> None:
    """Owner decision 3: honeypot and rug signals are the person's choice, never an agent's."""
    for code in ("SAFETY_FLAGGED", "SAFETY_UNKNOWN", "SAFETY_CHECK_DEFERRED"):
        finding = RiskReason(code)
        person = classify_reasons([finding], automated=False)
        assert person.allowed is True
        assert person.warnings == (finding,)
        automation = classify_reasons([finding], automated=True)
        assert automation.allowed is False
        assert automation.reasons == (finding,)


def test_no_safety_source_is_an_integrity_refusal_for_every_caller() -> None:
    """Without a source there is no token signal to warn about, so nobody passes."""
    for automated in (False, True):
        decision = classify_reasons([RiskReason("SAFETY_NOT_IMPLEMENTED")], automated=automated)
        assert decision.allowed is False
        assert decision.reasons == (RiskReason("SAFETY_NOT_IMPLEMENTED"),)


def test_a_safety_warning_never_blocks_a_reduce_only_exit() -> None:
    """A choice finding is a warning, and an exit skips every entry gate."""
    person = classify_reasons([RiskReason("SAFETY_FLAGGED")], automated=False)
    assert person.allowed is True

    allowed, reasons = evaluate_order(
        request=OrderRequest(
            chain="solana",
            token_address="Flagged111111111111111111111111111111111",
            side="sell",
            amount_usd=Decimal("1000"),
            quantity=Decimal("10"),
            idempotency_key="exit-flagged",
            reduce_only=True,
        ),
        snapshot=TokenSnapshot(
            chain="solana",
            address="Flagged111111111111111111111111111111111",
            symbol="RUG",
            name="Rug",
            price_usd=None,
            liquidity_usd=None,
            volume_24h_usd=None,
            price_change_m5=None,
            price_change_h1=None,
            price_change_h6=None,
            price_change_h24=None,
        ),
        quote=Quote(
            chain="solana",
            token_in="Flagged111111111111111111111111111111111",
            token_out="USDC",
            side="sell",
            amount_in=Decimal("10"),
            amount_out=Decimal("1000"),
            price=Decimal("100"),
            price_impact_pct=Decimal("9"),
            fee_usd=Decimal("0"),
            kind="jupiter",
            route=None,
            source=SourceRef("jupiter", None, utcnow()),
        ),
        current_position_value_usd=Decimal("1000"),
        open_positions=1,
        daily_realized_pnl_usd=Decimal("-100000"),
        limits=RiskLimits(min_order_usd=Decimal("1"), max_order_usd=Decimal("10")),
    )

    assert allowed is True
    assert reasons == ()


def test_a_clean_decision_has_no_warnings() -> None:
    decision = classify_reasons([], automated=True)

    assert decision.allowed is True
    assert decision.warnings == ()
    assert decision.to_dict()["warnings"] == []


def test_every_choice_code_has_plain_words_copy() -> None:
    for code in CHOICE_REASON_CODES:
        spec = reason(code)
        assert spec.message == message_for(code)
        assert spec.message != code
        assert "." in spec.message
