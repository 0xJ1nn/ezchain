# SPDX-License-Identifier: AGPL-3.0-or-later
"""Trailing-stop activation price (issue #870).

The Trade ticket carries a trail start price: below it the trailing stop
must hold however far the price falls, until the recorded peak has reached
the activation price. Without an activation price behaviour is unchanged.
Pure kernel cases only: no market read, clock or database.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from ezchain_core.protection import (
    ProtectionArm,
    ProtectionValidationError,
    evaluate_arm,
    validate_arm,
)

NOW = datetime(2026, 12, 15, tzinfo=UTC)


def make_arm(params: dict[str, str], *, peak: Decimal | None = None) -> ProtectionArm:
    return ProtectionArm(
        id="arm-1",
        chain="solana",
        token_address="So11111111111111111111111111111111111111112",
        token_symbol="TEST",
        kind="trailing_stop",
        status="armed",
        params=validate_arm("trailing_stop", params),
        peak_usd=peak,
        triggered_level_indexes=(),
        triggered_at=None,
        order_id=None,
        expires_at=None,
        profile_id=None,
        created_at=NOW,
        updated_at=NOW,
    )


def evaluate(arm: ProtectionArm, price: str) -> tuple[str, str, Decimal | None]:
    result = evaluate_arm(
        arm,
        price_usd=Decimal(price),
        position_quantity=Decimal("10"),
        position_avg_cost_usd=Decimal("100"),
        now=NOW,
    )
    return result.action, result.reason, result.peak_usd


def test_activation_price_is_optional_and_positive() -> None:
    params = validate_arm(
        "trailing_stop", {"trailing_pct": "10", "activation_price_usd": "120"}
    )
    assert params.activation_price_usd == Decimal("120")
    assert params.trailing_pct == Decimal("10")

    plain = validate_arm("trailing_stop", {"trailing_pct": "10"})
    assert plain.activation_price_usd is None


@pytest.mark.parametrize("bad", ["0", "-1"])
def test_activation_price_must_be_positive(bad: str) -> None:
    with pytest.raises(ProtectionValidationError) as caught:
        validate_arm(
            "trailing_stop", {"trailing_pct": "10", "activation_price_usd": bad}
        )
    assert caught.value.code == "PROTECTION_PARAM_RANGE"


def test_below_activation_the_arm_holds_and_never_triggers() -> None:
    # Peak 110 is above water but has not reached the 120 activation price.
    # The plain trailing threshold would be 99, and 90 crosses it; with the
    # activation price the arm must still hold.
    arm = make_arm(
        {"trailing_pct": "10", "activation_price_usd": "120"}, peak=Decimal("110")
    )
    assert evaluate(arm, "110") == ("hold", "ACTIVATION_NOT_REACHED", Decimal("110"))
    assert evaluate(arm, "90") == ("hold", "ACTIVATION_NOT_REACHED", Decimal("110"))


def test_peak_below_activation_is_recorded_so_activation_can_be_reached() -> None:
    arm = make_arm({"trailing_pct": "10", "activation_price_usd": "120"})
    action, reason, peak = evaluate(arm, "115")
    assert (action, reason) == ("hold", "ACTIVATION_NOT_REACHED")
    assert peak == Decimal("115")


def test_once_the_peak_reaches_activation_the_trail_is_live() -> None:
    arm = make_arm({"trailing_pct": "10", "activation_price_usd": "120"})
    # A tick at 130 records the peak past activation and holds (130 > 117).
    assert evaluate(arm, "130") == ("hold", "ARMED", Decimal("130"))
    # From then on the ordinary trailing rule decides, even below 120.
    reached = replace(arm, peak_usd=Decimal("130"))
    assert evaluate(reached, "119") == ("hold", "ARMED", Decimal("130"))
    assert evaluate(reached, "117") == ("trigger", "TRAILING_STOP", Decimal("130"))


def test_a_gap_straight_past_activation_activates_on_the_recorded_peak() -> None:
    arm = make_arm(
        {"trailing_pct": "10", "activation_price_usd": "120"}, peak=Decimal("130")
    )
    assert evaluate(arm, "100") == ("trigger", "TRAILING_STOP", Decimal("130"))


def test_activation_also_gates_a_price_distance_trail() -> None:
    arm = make_arm(
        {"trailing_price_usd": "5", "activation_price_usd": "120"}, peak=Decimal("110")
    )
    # Threshold would be 105; 100 crosses it, but activation was never reached.
    assert evaluate(arm, "100") == ("hold", "ACTIVATION_NOT_REACHED", Decimal("110"))


def test_without_activation_behaviour_is_unchanged() -> None:
    arm = make_arm({"trailing_pct": "10"}, peak=Decimal("110"))
    assert evaluate(arm, "110") == ("hold", "ARMED", Decimal("110"))
    assert evaluate(arm, "99") == ("trigger", "TRAILING_STOP", Decimal("110"))
