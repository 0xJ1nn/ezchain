# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choice findings warn for a person and refuse for automation.

Decision 3 does not relax an integrity gate. These tests pin the split: the pure gate
still produces the same reason codes, and one classifier decides whether each finding
refuses or warns based on who is asking and on the per-limit setting.
"""

from __future__ import annotations

from ezchain_core import (
    CHOICE_REASON_CODES,
    ChoicePolicy,
    RiskReason,
    classify_reasons,
    message_for,
    reason,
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
        "SAFETY_UNVERIFIED",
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
