# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

from decimal import Decimal

from ezchain_core.trade_policy import risk_to_stop_size


def test_risk_to_stop_sizes_quantity() -> None:
    # risk budget 10 USD, entry 100, stop 95 -> distance 5 -> 2 tokens
    assert risk_to_stop_size(Decimal("10"), Decimal("100"), Decimal("95")) == Decimal("2.00000000")


def test_risk_to_stop_rejects_zero_distance() -> None:
    assert risk_to_stop_size(Decimal("10"), Decimal("100"), Decimal("100")) is None


def test_risk_to_stop_rejects_bad_inputs() -> None:
    assert risk_to_stop_size(Decimal("0"), Decimal("100"), Decimal("95")) is None
    assert risk_to_stop_size(Decimal("10"), Decimal("0"), Decimal("95")) is None
    assert risk_to_stop_size(Decimal("10"), Decimal("100"), Decimal("0")) is None
