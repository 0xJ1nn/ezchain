# SPDX-License-Identifier: AGPL-3.0-or-later
"""What one scoped key may act on, checked where an order or approval is decided.

A key's global scopes say which verbs it may use; its resources and its own notional
ceiling say on what. An empty resource list is unrestricted (a key minted before the
columns existed), and ``<kind>:*`` allows every resource of that kind. Every denial is its
own taxonomy code, so a caller, a log and a translation name the same failure.

This module decides nothing about risk and holds no money: it returns a code and the
caller refuses. It never reads a key, a balance or a chain.
"""

from __future__ import annotations

from decimal import Decimal

from .api_keys import Principal

KEY_RESOURCE_DENIED = "KEY_RESOURCE_DENIED"
KEY_NOTIONAL_ABOVE_CEILING = "KEY_NOTIONAL_ABOVE_CEILING"


def named_resources(
    *, strategy_id: str | None, chain: str | None, token_address: str | None
) -> frozenset[str]:
    """Every resource an action names, in the one grammar the key stores.

    A token names its chain already, so it is the resource reported when both are
    known: a key allowed ``token:solana:<mint>`` is allowed that chain for that mint,
    and a key allowed ``chain:solana`` is allowed every token on it.
    """
    names: set[str] = set()
    if chain and token_address:
        names.add(f"token:{chain}:{token_address}")
    elif chain:
        names.add(f"chain:{chain}")
    if strategy_id:
        names.add(f"strategy:{strategy_id}")
    return frozenset(names)


def _allowed(allowed: frozenset[str], resource: str) -> bool:
    if resource in allowed or "*" in allowed:
        return True
    kind, _, rest = resource.partition(":")
    if f"{kind}:*" in allowed:
        return True
    if kind == "token":
        chain = rest.partition(":")[0]
        return f"chain:{chain}" in allowed or "chain:*" in allowed
    return False


def check(
    principal: Principal | None,
    *,
    strategy_id: str | None = None,
    chain: str | None = None,
    token_address: str | None = None,
    notional_usd: Decimal | None = None,
) -> str | None:
    """The denial code for this principal, or ``None`` when it may act.

    Resources are checked first: a key confined to one strategy cannot name another
    whatever the size. The ceiling is a second, independent bound on the order's own
    notional, so it holds even when the deployment's caps are higher. An unknown
    notional is not compared (the caller passes one only when it has a number), and a
    key with no ceiling is bounded only by the global limits.
    """
    if principal is None:
        return None
    if principal.allowed_resources:
        for resource in sorted(
            named_resources(strategy_id=strategy_id, chain=chain, token_address=token_address)
        ):
            if not _allowed(principal.allowed_resources, resource):
                return KEY_RESOURCE_DENIED
    ceiling = principal.max_notional_usd
    if ceiling is not None and notional_usd is not None and notional_usd > ceiling:
        return KEY_NOTIONAL_ABOVE_CEILING
    return None


__all__ = ["KEY_NOTIONAL_ABOVE_CEILING", "KEY_RESOURCE_DENIED", "check", "named_resources"]
