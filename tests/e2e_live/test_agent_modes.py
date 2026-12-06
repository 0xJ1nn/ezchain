# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agent permission modes and the scope of the keys that carry them.

The scoped-key boundary that exists today is pinned. The Ask, Auto and Bypass behaviours
the brief names are skipped with their owning fields until that code lands.
"""

from __future__ import annotations

import pytest

from ezchain_api.auth import required_scope


@pytest.mark.parametrize(
    ("method", "path", "scope"),
    [
        ("GET", "/api/v1/markets", "read"),
        ("POST", "/api/v1/paper/orders", "trade"),
        ("POST", "/api/v1/agent/keys", "admin"),
        ("POST", "/api/v1/system/kill-switch", "admin"),
    ],
)
def test_the_existing_scopes_are_enforced_by_route(method: str, path: str, scope: str) -> None:
    assert required_scope(method, path) == scope


def test_ask_mode_waits_for_a_person() -> None:
    pytest.skip("no Ask mode lifecycle exists on this build; AGENT owns the mode engine")


def test_auto_mode_passes_small_orders_and_holds_large_ones() -> None:
    pytest.skip("no Auto mode or budget decision exists; AGENT owns the mode engine")


def test_bypass_mode_trades_inside_limits_only() -> None:
    pytest.skip("Bypass is absent from every branch; AGENT owns the mode engine")


def test_a_session_key_cannot_trade_outside_its_scope() -> None:
    pytest.skip(
        "the optional scoped session key for Auto and Bypass is not built; "
        "LIVE-TRADE owns custody and AGENT owns the mode that uses it"
    )


def test_a_wallet_plugin_cannot_sign_outside_its_scope() -> None:
    pytest.skip(
        "no wallet plugin slot is wired to the execution pipeline; PLUGINS owns the slot "
        "and LIVE-TRADE owns the signing boundary"
    )
