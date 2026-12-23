# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a Fill from a confirmed Solana transaction's balance deltas (ADR-0060 §5).

The receipt is the only source of the fill's numbers. ``getTransaction`` with
``maxSupportedTransactionVersion: 0`` at commitment ``confirmed`` returns the transaction
and its metadata: the wallet owner's ``postTokenBalances − preTokenBalances`` per mint as
raw integer amount strings, the lamport balances, and ``meta.fee``. The UI amount is a
float and is never read; a missing field is unknown and refuses, never zero.

This module reads a receipt. It holds no key, signs nothing, writes no ledger and
contacts no node (the caller supplies the document it already fetched).
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, localcontext
from typing import Any, Final, Literal

from ezchain_core import Fill, exact_precision, exact_product

# The registered reason codes this module emits (ezchain_core.reason_codes owns them).
_UNREADABLE = "RECONCILIATION_FAILED"
_EXCEEDS = "RECEIPT_EXCEEDS_ORDER"

_LAMPORTS: Final = Decimal(10**9)
# A token account costs this much rent, which a transaction creating one pays and then
# holds as its own balance: it is not a loss, unlike the fee. Solana's documented value.
TOKEN_ACCOUNT_RENT_LAMPORTS: Final = 2_039_280
# Guard digits for the one derived number, a sell's per-token price (see _per_unit).
_PRICE_GUARD_DIGITS: Final = 6


class ReceiptUnreadable(ValueError):
    """The document is not a receipt this module can trust. Nothing is assumed."""

    code = _UNREADABLE


class ReceiptExceedsOrder(ValueError):
    """The receipt moved more than the approval allowed: it is not booked."""

    code = _EXCEEDS


def _amount(entry: Mapping[str, Any]) -> tuple[str, int, int]:
    """(mint, raw integer amount, decimals) from one token balance entry."""
    mint = entry.get("mint")
    owner = entry.get("owner")
    token_amount = entry.get("uiTokenAmount")
    if not isinstance(mint, str) or not mint:
        raise ReceiptUnreadable("a token balance names no mint")
    if not isinstance(owner, str) or not owner:
        raise ReceiptUnreadable("a token balance names no owner")
    if not isinstance(token_amount, Mapping):
        raise ReceiptUnreadable("a token balance has no amount")
    raw = token_amount.get("amount")
    decimals = token_amount.get("decimals")
    if not isinstance(raw, str) or not raw.isdigit():
        raise ReceiptUnreadable("a token amount is not a raw integer string")
    if isinstance(decimals, bool) or not isinstance(decimals, int) or decimals < 0:
        raise ReceiptUnreadable("a token amount has no decimals")
    return mint, int(raw), decimals


def _deltas(entries: list[Any], wallet: str) -> dict[str, int]:
    """Per mint, the wallet owner's sum of raw amounts (several accounts of one mint add up)."""
    out: dict[str, int] = {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ReceiptUnreadable("a token balance is not an object")
        mint, raw, _ = _amount(entry)
        if entry.get("owner") != wallet:
            continue
        out[mint] = out.get(mint, 0) + raw
    return out


def _meta(document: Mapping[str, Any]) -> Mapping[str, Any]:
    result = document.get("result")
    if not isinstance(result, Mapping):
        raise ReceiptUnreadable("the receipt has no result (it may not be confirmed yet)")
    meta = result.get("meta")
    if not isinstance(meta, Mapping):
        raise ReceiptUnreadable("the receipt has no metadata")
    return meta


def _signature(document: Mapping[str, Any]) -> str:
    result = document["result"]
    transaction = result.get("transaction")
    signatures = transaction.get("signatures") if isinstance(transaction, Mapping) else None
    if not isinstance(signatures, list) or not signatures or not isinstance(signatures[0], str):
        raise ReceiptUnreadable("the receipt has no transaction signature")
    return signatures[0]


def _require_fee_payer(document: Mapping[str, Any], wallet: str) -> None:
    """The first account key is the fee payer whose lamports ``pre/postBalances[0]`` are.

    A receipt for another account would price this wallet's SOL input from someone
    else's balance, so it is refused rather than read.
    """
    result = document["result"]
    transaction = result.get("transaction")
    message = transaction.get("message") if isinstance(transaction, Mapping) else None
    keys = message.get("accountKeys") if isinstance(message, Mapping) else None
    if not isinstance(keys, list) or not keys or not isinstance(keys[0], str):
        raise ReceiptUnreadable("the receipt names no fee payer")
    if keys[0] != wallet:
        raise ReceiptUnreadable(f"the fee payer {keys[0]} is not the wallet {wallet}")


def _lamports(meta: Mapping[str, Any], field: str) -> int:
    values = meta.get(field)
    if (
        not isinstance(values, list)
        or not values
        or isinstance(values[0], bool)
        or not isinstance(values[0], int)
    ):
        raise ReceiptUnreadable(f"the receipt has no {field}")
    return values[0]


def _per_unit(proceeds: Decimal, quantity: Decimal) -> Decimal:
    """``proceeds / quantity`` in a context sized from its operands, not the ambient one.

    This is the one derived number in a Fill: the ratio of two exact decimals need not
    be a decimal, so the quotient is computed at the precision its operands need (plus
    the money scale) instead of the default 28 digits. Notional and quantity stay exact.
    """
    with localcontext() as context:
        context.prec = exact_precision(proceeds, quantity, extra=_PRICE_GUARD_DIGITS)
        return proceeds / quantity


def fill_from_receipt(
    document: Mapping[str, Any],
    *,
    order_id: str,
    wallet: str,
    side: Literal["buy", "sell"],
    in_mint: str | None,
    out_mint: str | None,
    in_decimals: int,
    out_decimals: int,
    max_in_raw: int,
    min_out_raw: int,
    out_price_usd: Decimal,
    sol_price_usd: Decimal,
    ata_created: bool = False,
    in_price_usd: Decimal | None = None,
    max_sol_loss_lamports: int | None = None,
) -> Fill:
    """The Fill the receipt proves, or a typed refusal.

    The Fill describes the asset that was traded, on both sides:

    * ``quantity`` is the traded token's quantity -- what arrived for a buy (the
      output), what left for a sell (the input) -- in whole units.
    * ``price_usd`` is the traded token's USD price: the output's mark for a buy; for a
      sell, the USD proceeds divided by the tokens sold.
    * ``notional_usd`` is the trade's USD value: ``quantity * price_usd`` for a buy, the
      proceeds actually received for a sell.

    ``max_in_raw`` is the approved input amount and ``min_out_raw`` the approved floor, in
    raw units. A native-SOL input is what left the wallet beyond the network fee and any
    ATA rent: those are costs of broadcasting, not of the swap. ``sol_price_usd`` prices
    the network fee in USD on both sides. ``in_price_usd`` prices what a buy spent: with it
    the notional is the money that actually left the wallet and the price is that divided
    by what arrived, so cash and the ledger agree; without it a buy is valued at the
    output's mark. ``max_sol_loss_lamports`` is what a token-to-token swap may cost beyond
    the network fee, which is the rent of an account it created.

    A failed transaction returns a rejected (unbookable) Fill; a document that cannot
    prove its numbers raises :class:`ReceiptUnreadable`; a receipt that moved more than
    the approval, or that lost anything outside the trade, raises
    :class:`ReceiptExceedsOrder`.
    """
    if not wallet:
        raise ReceiptUnreadable("a receipt needs the wallet it belongs to")
    if isinstance(in_decimals, bool) or in_decimals < 0:
        raise ReceiptUnreadable("a receipt needs the input asset's decimals")
    if isinstance(out_decimals, bool) or out_decimals < 0:
        raise ReceiptUnreadable("a receipt needs the output asset's decimals")
    if max_in_raw < 0 or min_out_raw < 0:
        raise ReceiptUnreadable("an approval cannot be negative")
    if sol_price_usd <= 0:
        raise ReceiptUnreadable("pricing the network fee needs a positive SOL price")
    meta = _meta(document)
    signature = _signature(document)
    _require_fee_payer(document, wallet)
    pre_tokens = meta.get("preTokenBalances")
    post_tokens = meta.get("postTokenBalances")
    if not isinstance(pre_tokens, list) or not isinstance(post_tokens, list):
        raise ReceiptUnreadable("the receipt has no token balance lists")
    before = _deltas(pre_tokens, wallet)
    after = _deltas(post_tokens, wallet)
    mints = set(before) | set(after)
    deltas = {mint: after.get(mint, 0) - before.get(mint, 0) for mint in mints}

    pre_sol = _lamports(meta, "preBalances")
    post_sol = _lamports(meta, "postBalances")
    fee = meta.get("fee")
    if isinstance(fee, bool) or not isinstance(fee, int) or fee < 0:
        raise ReceiptUnreadable("the receipt has no network fee")
    sol_delta = post_sol - pre_sol
    rent = TOKEN_ACCOUNT_RENT_LAMPORTS if ata_created else 0

    if "err" not in meta:
        raise ReceiptUnreadable("the receipt has no transaction status")
    err = meta["err"]
    receipt: dict[str, Any] = {
        "signature": signature,
        "slot": document["result"].get("slot"),
        "sol_delta_lamports": sol_delta,
        "network_fee_lamports": fee,
        "token_deltas": {mint: value for mint, value in sorted(deltas.items())},
    }
    if err is not None:
        return Fill(
            order_id=order_id,
            side=side,
            quantity=Decimal(0),
            price_usd=Decimal(0),
            notional_usd=Decimal(0),
            fee_usd=Decimal(0),
            status="rejected",
            receipt={**receipt, "err": err},
            transaction_digest=signature,
        )

    # A spend is always negative: token deltas already carry their own sign, and the
    # lamport delta of a native-SOL spend is negative too. It also carries the network
    # fee and the rent of an ATA the wallet created and still holds, so those are added
    # back to leave only what the swap itself spent. The same two costs are added back to
    # a native-SOL output, where they reduced what the wallet actually received.
    if in_mint is None:
        in_delta = sol_delta + fee + rent
    else:
        in_delta = deltas.get(in_mint, 0)
    if out_mint is not None:
        out_delta = deltas.get(out_mint, 0)
    else:
        out_delta = sol_delta + fee + rent
    if in_mint is not None and in_delta > 0:
        raise ReceiptExceedsOrder(f"the input mint {in_mint} increased by {in_delta} raw")
    if out_mint is not None and out_delta < 0:
        raise ReceiptExceedsOrder(f"the output mint {out_mint} decreased by {out_delta} raw")
    spent = -in_delta
    received = out_delta
    if spent < 0 or received < 0:
        raise ReceiptExceedsOrder("a balance moved the wrong way for this order")
    if spent > max_in_raw:
        raise ReceiptExceedsOrder(f"spent {spent} raw of an approved {max_in_raw}")
    if received < min_out_raw:
        raise ReceiptExceedsOrder(f"received {received} raw under the floor {min_out_raw}")

    # The simulation refused a transaction that would touch anything else; the receipt has to
    # say the same. A loss outside the trade is not booked as a clean fill (ADR-0060 §5).
    for mint, delta in sorted(deltas.items()):
        if delta < 0 and mint not in (in_mint, out_mint):
            raise ReceiptExceedsOrder(f"another token, {mint}, decreased by {-delta} raw")
    if max_sol_loss_lamports is not None and in_mint is not None and out_mint is not None:
        lost = -sol_delta - fee
        if lost > max_sol_loss_lamports:
            raise ReceiptExceedsOrder(f"{lost} lamports left the wallet beyond the network fee")

    if side == "buy":
        quantity = Decimal(received) / (Decimal(10) ** out_decimals)
        if in_price_usd is None:
            price_usd = out_price_usd
            notional = exact_product(quantity, price_usd)
        else:
            notional = exact_product(Decimal(spent) / (Decimal(10) ** in_decimals), in_price_usd)
            price_usd = _per_unit(notional, quantity) if quantity > 0 else Decimal(0)
    else:
        quantity = Decimal(spent) / (Decimal(10) ** in_decimals)
        proceeds = exact_product(Decimal(received) / (Decimal(10) ** out_decimals), out_price_usd)
        notional = proceeds
        price_usd = _per_unit(proceeds, quantity)
    fee_usd = exact_product(Decimal(fee) / _LAMPORTS, sol_price_usd)
    receipt["in_raw"] = spent
    receipt["out_raw"] = received
    if out_mint is None:
        receipt["sol_spent_lamports"] = -sol_delta
    if ata_created:
        receipt["ata_created"] = True
    return Fill(
        order_id=order_id,
        side=side,
        quantity=quantity,
        price_usd=price_usd,
        notional_usd=notional,
        fee_usd=fee_usd,
        status="filled",
        receipt=receipt,
        transaction_digest=signature,
    )


__all__ = [
    "ReceiptExceedsOrder",
    "ReceiptUnreadable",
    "fill_from_receipt",
]
