# SPDX-License-Identifier: AGPL-3.0-or-later
"""Auto-profile tag boundaries.

The profile is derived from the served metadata alone. Every tag is evidence-led: a
missing input yields no tag, so a profile never guesses what the sources did not answer.
The observations below are recorded-shaped fixtures, not live calls.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from ezchain_adapters.metadata import TokenMetadataObservation
from ezchain_api.services.metadata.build import build_response
from ezchain_api.services.profiles import derive_profile
from ezchain_core import SourceRef

CHECKS = (
    "mint_revoked",
    "freeze_revoked",
    "lp_burned_or_locked",
    "top_10_under_30",
    "dev_under_5",
    "sells_work",
    "buy_sell_tax",
)


def _metric(value: str | bool | None) -> dict[str, Any]:
    return {
        "value": None if value is None else str(value),
        "known": value is not None,
        "unit": "",
        "source": None,
        "observed_at": None,
    }


def _metadata(
    *,
    chain: str = "solana",
    address: str = "Token1111111111111111111111111111111111111",
    symbol: str | None = "TOKEN",
    name: str | None = "Token",
    age: str | None = "1800",
    lp_state: str | None = "burned",
    statuses: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "chain": chain,
        "address": address,
        "symbol": _metric(symbol),
        "name": _metric(name),
        "market": {"price_usd": _metric("1"), "market_cap_usd": _metric("1000000000")},
        "liquidity": {"state": _metric(lp_state)},
        "holders": {},
        "pair_age_seconds": _metric(age),
        "windows": {},
        "safety": {
            "checks": {
                key: {"status": (statuses or {}).get(key, "pass"), "value": None, "reason": None}
                for key in CHECKS
            }
        },
        "degraded": [],
    }


def test_chain_tag_comes_from_the_served_token() -> None:
    assert derive_profile(_metadata(chain="base"))["tags"]["chain"] == "base"
    assert derive_profile(_metadata(chain=""))["tags"]["chain"] is None


def test_stablecoin_uses_the_registered_quote_asset_address() -> None:
    metadata = _metadata(address="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", symbol="USDC")
    profile = derive_profile(metadata)
    assert profile["tags"]["type"] == "stablecoin"
    assert profile["default_exit_profile"] == "Stablecoin"


def test_major_uses_the_registered_native_asset_symbol() -> None:
    metadata = _metadata(chain="ethereum", symbol="WETH", age="86400")
    profile = derive_profile(metadata)
    assert profile["tags"]["type"] == "major"
    assert profile["tags"]["age"] == "established"
    assert profile["default_exit_profile"] == "Majors swing"


def test_meme_needs_an_explicit_self_description() -> None:
    profile = derive_profile(_metadata(name="Meme token", age="900"))
    assert profile["tags"]["type"] == "meme"
    assert profile["default_exit_profile"] == "Fast meme"
    assert derive_profile(_metadata(name="Launch token"))["tags"]["type"] is None


def test_bridged_needs_an_explicit_bridged_label() -> None:
    profile = derive_profile(_metadata(symbol="USDC.e", name="Bridged USDC"))
    assert profile["tags"]["type"] == "bridged"
    assert profile["default_exit_profile"] == "Standard"


def test_stablecoin_wins_over_a_bridged_symbol_on_the_registered_address() -> None:
    metadata = _metadata(address="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", symbol="USDC.e")
    assert derive_profile(metadata)["tags"]["type"] == "stablecoin"


def test_age_boundaries() -> None:
    cases = (
        ("3599", "new"),
        ("3600", "young"),
        ("86399", "young"),
        ("86400", "established"),
        ("120000", "established"),
    )
    for age, expected in cases:
        assert derive_profile(_metadata(age=age))["tags"]["age"] == expected, age


def test_liquidity_states_and_the_unlocked_warning() -> None:
    for state in ("burned", "locked", "unlocked"):
        profile = derive_profile(_metadata(lp_state=state))
        assert profile["tags"]["liquidity"] == state
        assert bool(profile["warnings"]) is (state == "unlocked")
    unknown = derive_profile(_metadata(lp_state=None))
    assert unknown["tags"]["liquidity"] is None
    assert unknown["warnings"] == []


def test_risk_from_the_seven_checks() -> None:
    assert derive_profile(_metadata())["tags"]["risk"] == "low"
    failed = derive_profile(_metadata(statuses={"top_10_under_30": "fail"}))
    assert failed["tags"]["risk"] == "high"
    assert failed["default_exit_profile"] == "Standard"
    incomplete = derive_profile(_metadata(statuses={"mint_revoked": "unknown"}))
    assert incomplete["tags"]["risk"] is None
    unknown = derive_profile({"safety": {"checks": {}}})
    assert unknown["tags"]["risk"] is None


def test_unknown_input_yields_no_tag() -> None:
    profile = derive_profile({})
    assert profile["tags"] == {
        "chain": None,
        "type": None,
        "age": None,
        "liquidity": None,
        "risk": None,
    }
    assert profile["default_exit_profile"] == "Standard"
    assert profile["warnings"] == []


def test_response_carries_the_profile_without_losing_provenance() -> None:
    now = datetime(2026, 11, 22, 12, tzinfo=UTC)
    observation = TokenMetadataObservation(
        chain="solana",
        address="Token1111111111111111111111111111111111111",
        source=SourceRef("dexscreener", "https://dexscreener.com", now - timedelta(seconds=20)),
        name="Meme token",
        symbol="MEME",
        price_usd=Decimal("0.001"),
        liquidity_usd=Decimal("42000"),
        pair_created_at=now - timedelta(minutes=30),
    )
    result = build_response(observation)
    assert result["profile"]["tags"]["age"] == "new"
    assert result["profile"]["tags"]["type"] == "meme"
    assert result["market"]["liquidity_usd"]["source"]["name"] == "dexscreener"
