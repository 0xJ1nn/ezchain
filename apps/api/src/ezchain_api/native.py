# SPDX-License-Identifier: AGPL-3.0-or-later
"""Typed client for the in-process PyO3 bridge (ADR-0052 integration contract).

The compiled ``ezchain_bridge`` extension is a prerequisite, not an optional
accelerator. It is probed once at import; if it is absent the failure is recorded and
every wrapper raises :class:`NativeBridgeUnavailable` with the command that builds it
(``bash tools/build-native.sh``). There is no Python fallback: a Rust-owned layer that
silently ran the Python original hid a missing build artifact behind correct-looking
results, which is unacceptable on a money path. ``using_rust()`` remains as a diagnostic
so an operator can confirm which backend would serve a call.

The client stays in ``apps/api`` rather than ``packages/core-py`` because the money and
scope contracts it wraps belong to this application layer; a core-py module must never
import the application layer. No wrapper imports the Python originals — doing so would
reintroduce the fallback this module exists to remove.

The money wrappers preserve the Python originals' signatures: they accept a ``Decimal``
or an ``int``, take ``field`` as a keyword argument, and return the same type. A
``Decimal`` crosses the FFI as its exact string spelling because the bridge accepts
decimal strings or ints, never ``Decimal`` objects. Every other value is passed to the
bridge unchanged so the bridge's own typed refusals decide the call. No exception is
caught around a bridge call: bridge-originated errors keep the original exception
class, message, ``code`` and ``message`` attributes, so callers see one contract.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any, cast

from ezchain_core.ledger import (
    AccountBalance,
    LedgerEntry,
    LedgerSeal,
    _canonical_decimal,
    _canonical_timestamp,
)

_BRIDGE_MODULE = "ezchain_bridge"

_UNAVAILABLE_MESSAGE = (
    "ezchain_bridge native extension is unavailable; build and install it with "
    "`bash tools/build-native.sh` before running the app or the gate"
)


class NativeBridgeUnavailable(RuntimeError):
    """The compiled bridge is missing; no Python fallback will silently take over."""


_BRIDGE_ERROR: BaseException | None = None


def _load_bridge() -> Any:
    """Import the compiled extension once; return ``None`` and record why on failure."""
    global _BRIDGE_ERROR
    try:
        return importlib.import_module(_BRIDGE_MODULE)
    except Exception as exc:  # noqa: BLE001 - any load failure leaves the client fail-closed
        _BRIDGE_ERROR = exc
        return None


_BRIDGE: Any = _load_bridge()


def _require_bridge() -> Any:
    """Return the loaded bridge, or raise the typed fail-closed error."""
    if _BRIDGE is None:
        detail = f" ({_BRIDGE_ERROR})" if _BRIDGE_ERROR is not None else ""
        raise NativeBridgeUnavailable(_UNAVAILABLE_MESSAGE + detail)
    return _BRIDGE


def using_rust() -> bool:
    """Whether the compiled bridge loaded and will serve the typed wrapper."""
    return _BRIDGE is not None


def normalize_scopes(scopes: Sequence[str] | None) -> tuple[str, ...]:
    """Normalise a scope grant, raising ``ApiKeyError`` on refusal (unchanged contract)."""
    return cast(tuple[str, ...], _require_bridge().normalize_scopes(scopes))


def _bridge_money_arg(value: object) -> str | int | object:
    """The bridge's accepted form of a money value.

    ``Decimal`` is the type callers use; the bridge takes its exact spelling instead.
    Every other value (including a float or a bool) is handed to the bridge unchanged so
    its original typed refusal decides the call. There is no Python original to fall
    back to.
    """
    if isinstance(value, Decimal):
        return str(value)
    return value


def quantize_money(value: object, *, field: str = "amount") -> Decimal:
    """Round a computed amount to the ledger quantum, half-even (unchanged contract)."""
    return Decimal(_require_bridge().quantize_money(_bridge_money_arg(value), field))


def floor_money(value: object, *, field: str = "amount") -> Decimal:
    """Round a computed amount down to the ledger minor unit (unchanged contract)."""
    return Decimal(_require_bridge().floor_money(_bridge_money_arg(value), field))


def to_minor_units(value: object, *, field: str = "amount") -> int:
    """Exact integer count of ledger minor units (unchanged contract)."""
    return cast(int, _require_bridge().to_minor_units(_bridge_money_arg(value), field))


def from_minor_units(minor: int) -> Decimal:
    """Inverse scaling of an exact minor-unit count (unchanged contract)."""
    return Decimal(_require_bridge().from_minor_units(_bridge_money_arg(minor)))


def normalize_method(method: str) -> str:
    """Normalise an HTTP method to a bounded metric label (unchanged contract)."""
    return cast(str, _require_bridge().normalize_method(method))


def _seal_entry(entry: LedgerEntry) -> tuple[object, ...]:
    """One leg in the kernel's wire form: the canonical lexemes the seal commits to.

    The canonical spellings are the oracle's own projection helpers, not its seal:
    the seal, the verification order and the replay fold below run only in Rust.
    """
    return (
        entry.account,
        entry.asset,
        _canonical_decimal(entry.amount),
        _canonical_decimal(entry.usd_value),
        entry.kind,
        entry.group_id,
        _canonical_timestamp(entry.created_at),
        entry.wallet_id,
        entry.bucket_id,
        entry.actor_kind,
        entry.actor_id,
        entry.book,
    )


def seal_entries(entries: Iterable[LedgerEntry]) -> LedgerSeal:
    """Seal an ordered tape (unchanged contract; the fold runs in Rust)."""
    count, head = _require_bridge().seal_entries([_seal_entry(entry) for entry in entries])
    return LedgerSeal(count=count, head=head)


def verify_seal(entries: Iterable[LedgerEntry], seal: LedgerSeal) -> None:
    """Recompute the seal and raise ``LedgerTamperedError`` on any difference."""
    _require_bridge().verify_seal([_seal_entry(entry) for entry in entries], seal.count, seal.head)


def replay_balances(entries: Iterable[LedgerEntry]) -> tuple[AccountBalance, ...]:
    """Project every account's balance from one tape (unchanged contract)."""
    projected = _require_bridge().replay_balances(
        [
            (entry.account, entry.asset, str(entry.amount), str(entry.usd_value), entry.kind)
            for entry in entries
        ]
    )
    return tuple(
        AccountBalance(account=account, amount=Decimal(amount), usd_minor=int(usd_minor))
        for account, amount, usd_minor in projected
    )


__all__ = [
    "NativeBridgeUnavailable",
    "floor_money",
    "from_minor_units",
    "normalize_method",
    "normalize_scopes",
    "quantize_money",
    "replay_balances",
    "seal_entries",
    "to_minor_units",
    "using_rust",
    "verify_seal",
]
