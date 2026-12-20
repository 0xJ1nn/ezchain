# SPDX-License-Identifier: AGPL-3.0-or-later
"""The effect layer of binding: what a simulated swap would do to the wallet (ADR-0060 §2).

Structure binding proves *which programs* a message calls. This proves *what it does to
the wallet*: the input token decreases by at most the approved amount, the output
increases by at least ``min_out``, no other wallet-owned account decreases, and SOL
decreases by at most fee + the priority-fee cap + ATA rent.

The numbers come from a simulation's account diffs (raw integer amounts with decimals),
never from a quote and never from a float. An unreadable diff is unknown and refuses; it
is never zero.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from ezchain_core import exact_product

_SIMULATION_FAILED: Final = "SIMULATION_FAILED"
# A token account's rent. A transaction that creates one pays it and then holds it as
# the new account's balance, so it is a cost of the swap but not a loss.
TOKEN_ACCOUNT_RENT_LAMPORTS: Final = 2_039_280


class EffectViolation(ValueError):
    """The simulated effect is outside the approval, or unreadable. Nothing is booked."""

    code = _SIMULATION_FAILED


@dataclass(frozen=True)
class AccountDiff:
    """One account's change, in its own units: lamports or a raw token amount."""

    account: str
    owner: str
    mint: str | None  # None for a native-SOL account
    pre: int
    post: int
    decimals: int = 9

    @property
    def delta(self) -> int:
        return self.post - self.pre


@dataclass(frozen=True)
class WalletEffect:
    """The approved effect, read from the diffs: what the wallet spent and received."""

    spent_raw: int
    received_raw: int
    in_mint: str | None
    in_decimals: int
    out_decimals: int
    sol_delta_lamports: int
    fee_lamports: int
    priority_fee_lamports: int
    rent_lamports: int

    def spent(self) -> Decimal:
        return Decimal(self.spent_raw) / (Decimal(10) ** self.in_decimals)

    def received(self) -> Decimal:
        return Decimal(self.received_raw) / (Decimal(10) ** self.out_decimals)


def _amount(entry: Mapping[str, Any], name: str) -> int:
    value = entry.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise EffectViolation(f"the simulation's {name} is not a raw integer amount")
    return value


def _diff(entry: Mapping[str, Any]) -> AccountDiff:
    account = entry.get("account")
    owner = entry.get("owner")
    mint = entry.get("mint")
    if not isinstance(account, str) or not account:
        raise EffectViolation("an account diff names no account")
    if not isinstance(owner, str) or not owner:
        raise EffectViolation("an account diff names no owner")
    if mint is not None and (not isinstance(mint, str) or not mint):
        raise EffectViolation("an account diff names an empty mint")
    decimals = entry.get("decimals", 9)
    if isinstance(decimals, bool) or not isinstance(decimals, int) or decimals < 0:
        raise EffectViolation("an account diff has no decimals")
    return AccountDiff(
        account=account,
        owner=owner,
        mint=mint,
        pre=_amount(entry, "pre"),
        post=_amount(entry, "post"),
        decimals=decimals,
    )


def wallet_effect(
    diffs: list[Any],
    *,
    wallet: str,
    in_mint: str | None,
    out_mint: str | None,
    in_decimals: int,
    out_decimals: int,
    fee_lamports: int,
    priority_fee_lamports: int,
    ata_created: bool = False,
) -> WalletEffect:
    """Sum the wallet owner's diffs and name the input and output.

    ``in_mint``/``out_mint`` are the mints the order spends and receives; ``None`` means
    native SOL on that side. Every other wallet-owned account that decreases is a
    violation: the transaction moved something the order did not approve.
    """
    if not wallet:
        raise EffectViolation("a wallet effect needs the wallet")
    if fee_lamports < 0 or priority_fee_lamports < 0:
        raise EffectViolation("a fee cannot be negative")
    parsed = [_diff(entry) for entry in diffs]
    mine = [item for item in parsed if item.owner == wallet]
    if not mine:
        raise EffectViolation("the simulation has no account owned by the wallet")

    spent = 0
    received = 0
    sol_delta = 0
    for item in mine:
        if item.mint is None:
            sol_delta += item.delta
            continue
        if item.mint == in_mint:
            spent -= item.delta
        elif item.mint == out_mint:
            received += item.delta
        elif item.delta < 0:
            raise EffectViolation(
                f"the transaction decreases {item.mint}, which the order did not spend"
            )
    if in_mint is None and out_mint is not None:
        # Native SOL in: the wallet's lamport loss, less the network costs (the fee, the
        # priority fee and the rent of an ATA it created), is the swap's input.
        rent_cost = TOKEN_ACCOUNT_RENT_LAMPORTS if ata_created else 0
        spent = -sol_delta - fee_lamports - priority_fee_lamports - rent_cost
    if out_mint is None:
        # Native SOL out: the wallet's lamport delta plus what the chain took from the
        # same balance to settle it (the fee and the priority fee), so the output is the
        # gross proceeds both fees were charged against. Rent is not added back here: it
        # stays in the account it created, and the caller's rent check covers it.
        received = sol_delta + fee_lamports + priority_fee_lamports
    rent = TOKEN_ACCOUNT_RENT_LAMPORTS if ata_created else 0
    if spent < 0 or received < 0:
        raise EffectViolation("the wallet's balance moved the wrong way for this order")
    return WalletEffect(
        spent_raw=spent,
        received_raw=received,
        in_mint=in_mint,
        in_decimals=in_decimals,
        out_decimals=out_decimals,
        sol_delta_lamports=sol_delta,
        fee_lamports=fee_lamports,
        priority_fee_lamports=priority_fee_lamports,
        rent_lamports=rent,
    )


def check_effect(
    effect: WalletEffect,
    *,
    max_in_raw: int,
    min_out_raw: int,
    max_priority_fee_lamports: int,
) -> None:
    """The four bounds of ADR-0060 §2, each a typed refusal.

    ``max_in_raw`` is the approved input amount and ``min_out_raw`` the approved floor,
    both in raw units. ``max_priority_fee_lamports`` is the configured cap (0 means no
    priority fee was approved at all).
    """
    if max_in_raw < 0 or min_out_raw < 0 or max_priority_fee_lamports < 0:
        raise EffectViolation("an approval bound cannot be negative")
    if effect.spent_raw > max_in_raw:
        raise EffectViolation(f"spent {effect.spent_raw} raw of an approved {max_in_raw}")
    if effect.received_raw < min_out_raw:
        raise EffectViolation(f"received {effect.received_raw} raw under the floor {min_out_raw}")
    if effect.priority_fee_lamports > max_priority_fee_lamports:
        raise EffectViolation(
            f"priority fee {effect.priority_fee_lamports} lamports over the cap "
            f"{max_priority_fee_lamports}"
        )
    if effect.in_mint is not None and -effect.sol_delta_lamports > (
        effect.fee_lamports + max_priority_fee_lamports + effect.rent_lamports
    ):
        # The swap's input is compared above; this bound covers only its SOL costs.
        raise EffectViolation("the wallet lost more SOL than the fee, the cap and the rent")


def effect_notional(effect: WalletEffect, out_price_usd: Decimal) -> Decimal:
    """The received amount priced in USD: the one number a caller may display."""
    return exact_product(effect.received(), out_price_usd)


__all__ = [
    "AccountDiff",
    "EffectViolation",
    "TOKEN_ACCOUNT_RENT_LAMPORTS",
    "WalletEffect",
    "check_effect",
    "effect_notional",
    "wallet_effect",
]
