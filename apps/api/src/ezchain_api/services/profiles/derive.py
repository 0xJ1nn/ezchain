# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure derivation of coin tags from a served metadata response.

A tag is written only when the response carries evidence for it. An unregistered chain,
an unknown pair age or a check with no verdict stays untagged rather than becoming a guess:
a profile is data for the user and the agent to read, never a risk verdict. The rules read
the same registry the chain API serves, so no chain name is hard-coded here.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from ezchain_adapters.registry import BY_ID

CHECK_NAMES: tuple[str, ...] = (
    "mint_revoked",
    "freeze_revoked",
    "lp_burned_or_locked",
    "top_10_under_30",
    "dev_under_5",
    "sells_work",
    "buy_sell_tax",
)

EXIT_PROFILES: Mapping[str, str] = {
    "stablecoin": "Stablecoin",
    "major": "Majors swing",
    "meme": "Fast meme",
    "bridged": "Standard",
}

LP_UNLOCKED_WARNING = "LP is unlocked: no burn or lock was observed."


def _section(root: Mapping[str, Any], *path: str) -> Mapping[str, Any] | None:
    node: Any = root
    for key in path:
        if not isinstance(node, Mapping):
            return None
        node = node.get(key)
    return node if isinstance(node, Mapping) else None


def _metric(root: Mapping[str, Any], *path: str) -> Any:
    metric = _section(root, *path)
    if metric is None or metric.get("known") is not True:
        return None
    return metric.get("value")


def _text(root: Mapping[str, Any], key: str) -> str | None:
    value = _metric(root, key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _number(root: Mapping[str, Any], *path: str) -> Decimal | None:
    value = _metric(root, *path)
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _same_address(first: str, second: str, *, case_insensitive: bool) -> bool:
    if case_insensitive:
        return first.strip().casefold() == second.strip().casefold()
    return first.strip() == second.strip()


def _type_tag(root: Mapping[str, Any], chain: str | None, address: str | None) -> str | None:
    meta = BY_ID.get(chain.casefold()) if chain is not None else None
    symbol = _text(root, "symbol")
    name = _text(root, "name")

    if meta is not None and address is not None and meta.quote_asset is not None:
        if _same_address(
            address,
            meta.quote_asset.address,
            case_insensitive=meta.family == "evm",
        ):
            return "stablecoin"

    label = f"{symbol or ''} {name or ''}".casefold()
    if "bridged" in label or (symbol is not None and symbol.casefold().endswith(".e")):
        return "bridged"

    if meta is not None and symbol is not None:
        native = meta.native_asset.casefold()
        if symbol.casefold() in {native, f"w{native}"}:
            return "major"

    if "meme" in label:
        return "meme"
    return None


def _age_tag(root: Mapping[str, Any]) -> str | None:
    age = _number(root, "pair_age_seconds")
    if age is None or age < 0:
        return None
    if age < Decimal(3600):
        return "new"
    if age < Decimal(86400):
        return "young"
    return "established"


def _liquidity_tag(root: Mapping[str, Any]) -> str | None:
    state = _metric(root, "liquidity", "state")
    return state if state in {"burned", "locked", "unlocked"} else None


def _risk_tag(root: Mapping[str, Any]) -> str | None:
    checks = _section(root, "safety", "checks")
    if checks is None or not set(CHECK_NAMES) <= set(checks):
        return None
    statuses = [
        checks[name].get("status") for name in CHECK_NAMES if isinstance(checks[name], Mapping)
    ]
    if "fail" in statuses:
        return "high"
    if all(status == "pass" for status in statuses):
        return "low"
    return None


def derive_profile(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Turn one served metadata response into tags, a default exit and any warnings."""
    raw_chain = metadata.get("chain")
    chain = raw_chain.strip() or None if isinstance(raw_chain, str) else None
    raw_address = metadata.get("address")
    address = raw_address.strip() or None if isinstance(raw_address, str) else None

    coin_type = _type_tag(metadata, chain, address)
    liquidity = _liquidity_tag(metadata)
    warnings = [LP_UNLOCKED_WARNING] if liquidity == "unlocked" else []
    return {
        "tags": {
            "chain": chain,
            "type": coin_type,
            "age": _age_tag(metadata),
            "liquidity": liquidity,
            "risk": _risk_tag(metadata),
        },
        "default_exit_profile": EXIT_PROFILES.get(coin_type or "", "Standard"),
        "warnings": warnings,
    }
