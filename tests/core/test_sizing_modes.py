# SPDX-License-Identifier: AGPL-3.0-or-later
"""Three sizing modes, one server-side resolver (#700)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from ezchain_core.trade_policy import PolicyError, risk_to_stop_size, size_amount_usd


def _code(exc: pytest.ExceptionInfo[PolicyError]) -> str:
    return exc.value.code


def test_fixed_usd_is_the_notional_it_names() -> None:
    assert size_amount_usd("usd", Decimal("25"), None) == Decimal("25.00")


def test_equity_percent_uses_the_account_equity() -> None:
    assert size_amount_usd("equity_pct", Decimal("2"), Decimal("10000")) == Decimal("200.00")


def test_equity_percent_without_equity_is_refused() -> None:
    with pytest.raises(PolicyError) as exc:
        size_amount_usd("equity_pct", Decimal("2"), None)
    assert _code(exc) == "EQUITY_UNKNOWN"


def test_risk_sizing_sets_the_loss_at_the_stop_to_the_budget() -> None:
    # $10 of risk over a 5% stop means $200 of notional; a 5% drop loses $10.
    assert size_amount_usd("risk", Decimal("10"), None, stop_loss_pct=Decimal("5")) == Decimal(
        "200.00"
    )
    notional = size_amount_usd("risk", Decimal("10"), None, stop_loss_pct=Decimal("5"))
    assert notional * Decimal("0.05") == Decimal("10.00")


def test_risk_sizing_matches_the_quantity_helper() -> None:
    risk = Decimal("10")
    entry = Decimal("2")
    stop_pct = Decimal("5")
    notional = size_amount_usd("risk", risk, None, stop_loss_pct=stop_pct)
    quantity = risk_to_stop_size(risk, entry, entry * (1 - stop_pct / 100))
    assert quantity is not None
    assert notional == (quantity * entry).quantize(Decimal("0.01"))


def test_risk_sizing_needs_a_usable_stop() -> None:
    for stop in (None, Decimal("0"), Decimal("100"), Decimal("-5")):
        with pytest.raises(PolicyError) as exc:
            size_amount_usd("risk", Decimal("10"), None, stop_loss_pct=stop)
        assert _code(exc) == "POLICY_INVALID"


def test_bad_values_and_modes_are_refused() -> None:
    for mode, value in (
        ("usd", Decimal("0")),
        ("usd", Decimal("-1")),
        ("equity_pct", Decimal("0")),
        ("equity_pct", Decimal("101")),
        ("risk", Decimal("0")),
        ("lottery", Decimal("1")),
    ):
        with pytest.raises(PolicyError) as exc:
            size_amount_usd(mode, value, Decimal("10000"), stop_loss_pct=Decimal("5"))  # type: ignore[arg-type]
        assert _code(exc) == "POLICY_INVALID"
