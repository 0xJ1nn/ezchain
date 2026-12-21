# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Solana receipt becomes a Fill from the wallet's exact balance deltas (L3, ADR-0060 §5).

The numbers come from the transaction's own metadata (``pre/postTokenBalances`` raw
integer amounts and lamport balances), never from a quote and never from a float. The
fixtures are constructed JSON-RPC documents; no key, funded address or live transaction is
involved.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from ezchain_adapters.chains.solana_receipt import (
    TOKEN_ACCOUNT_RENT_LAMPORTS,
    ReceiptExceedsOrder,
    ReceiptUnreadable,
    fill_from_receipt,
)

WALLET = "Wallet111111111111111111111111111111111111111"
MINT_IN = "MintIn11111111111111111111111111111111111111"
MINT_OUT = "MintOut1111111111111111111111111111111111111"
SIGNATURE = "5" * 88
SOL_PRICE = Decimal("1")


def token_balance(account: str, mint: str, amount: str, decimals: int, owner: str = WALLET) -> dict:
    return {
        "accountIndex": 0,
        "mint": mint,
        "owner": owner,
        "programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        "uiTokenAmount": {
            # uiAmount is a float: it must never be read. It is deliberately wrong here.
            "amount": amount,
            "decimals": decimals,
            "uiAmount": 9.99,
            "uiAmountString": "9.99",
        },
    }


def receipt(
    *,
    pre_tokens: list[dict],
    post_tokens: list[dict],
    pre_sol: int,
    post_sol: int,
    fee: int = 5000,
    err: object = None,
    fee_payer: str = WALLET,
) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "slot": 1,
            "blockTime": 1,
            "transaction": {
                "signatures": [SIGNATURE],
                "message": {"accountKeys": [fee_payer]},
            },
            "meta": {
                "err": err,
                "fee": fee,
                "preBalances": [pre_sol],
                "postBalances": [post_sol],
                "preTokenBalances": pre_tokens,
                "postTokenBalances": post_tokens,
                "innerInstructions": [],
            },
        },
    }


def buy_receipt(**overrides: object) -> dict:
    """Spend 1_000_000 raw of a 6-decimal mint in, receive 500 raw of a 9-decimal one."""
    kwargs: dict = {
        "pre_tokens": [
            token_balance("in", MINT_IN, "1000000", 6),
        ],
        "post_tokens": [
            token_balance("in", MINT_IN, "0", 6),
            token_balance("out", MINT_OUT, "500", 9),
        ],
        "pre_sol": 2_000_000_000,
        "post_sol": 1_995_000_000,  # 5_000_000 lamports spent: 5000 fee + 4_995_000 elsewhere
    }
    kwargs.update(overrides)
    return receipt(**kwargs)  # type: ignore[arg-type]


def sol_buy_receipt(*, swap: int, fee: int = 5000, ata_created: bool = False) -> dict:
    """A buy funded with native SOL: ``swap`` lamports leave for tokens, plus fee and rent."""
    rent = TOKEN_ACCOUNT_RENT_LAMPORTS if ata_created else 0
    return receipt(
        pre_tokens=[],
        post_tokens=[token_balance("out", MINT_OUT, "500", 9)],
        pre_sol=2_000_000_000,
        post_sol=2_000_000_000 - fee - rent - swap,
        fee=fee,
    )


def test_a_buy_fill_comes_from_the_token_deltas() -> None:
    fill = fill_from_receipt(
        buy_receipt(),
        order_id="order-1",
        wallet=WALLET,
        side="buy",
        in_mint=MINT_IN,
        out_mint=MINT_OUT,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=400,
        out_price_usd=Decimal("2"),
        sol_price_usd=SOL_PRICE,
    )

    # A buy trades the output: the quantity is what arrived.
    assert fill.quantity == Decimal("500") / Decimal(10**9)
    assert fill.notional_usd == Decimal("500") / Decimal(10**9) * Decimal("2")
    assert fill.price_usd == Decimal("2")
    assert fill.receipt["network_fee_lamports"] == 5000
    assert fill.status == "filled"
    assert fill.transaction_digest == SIGNATURE


def test_a_sell_fill_comes_from_the_token_deltas() -> None:
    document = receipt(
        pre_tokens=[token_balance("in", MINT_OUT, "500", 9)],
        post_tokens=[
            token_balance("in", MINT_OUT, "0", 9),
            token_balance("out", MINT_IN, "1100000", 6),
        ],
        pre_sol=2_000_000_000,
        post_sol=1_999_995_000,
    )

    fill = fill_from_receipt(
        document,
        order_id="order-2",
        wallet=WALLET,
        side="sell",
        in_mint=MINT_OUT,
        out_mint=MINT_IN,
        in_decimals=9,
        out_decimals=6,
        max_in_raw=500,
        min_out_raw=1_000_000,
        out_price_usd=Decimal("0.5"),
        sol_price_usd=SOL_PRICE,
    )

    # A sell trades the input: the quantity is what left, the notional is the proceeds
    # (1_100_000 raw of a 6-decimal quote at 0.5) and the price is USD per token sold.
    assert fill.quantity == Decimal("500") / Decimal(10**9)
    assert fill.notional_usd == Decimal("0.55")
    assert fill.price_usd == Decimal("1100000")
    assert fill.status == "filled"


def test_native_sol_as_the_output_adds_the_fee() -> None:
    document = receipt(
        pre_tokens=[token_balance("in", MINT_IN, "1000000", 6)],
        post_tokens=[token_balance("in", MINT_IN, "0", 6)],
        pre_sol=1_000_000_000,
        post_sol=1_002_000_000,
        fee=5000,
    )

    fill = fill_from_receipt(
        document,
        order_id="order-3",
        wallet=WALLET,
        side="sell",
        in_mint=MINT_IN,
        out_mint=None,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
    )

    # Lamports went up by 2_000_000 and the network fee was 5_000: the wallet's net gain
    # is the delta plus the fee it paid.
    assert fill.receipt["out_raw"] == 2_005_000


def test_a_native_sol_buy_of_exactly_the_approval_is_booked() -> None:
    # The wallet's lamport delta carries the network fee, which is not swap input: an
    # exact-size buy must not be refused just because the fee was paid too.
    fill = fill_from_receipt(
        sol_buy_receipt(swap=1_000_000),
        order_id="order-sol-1",
        wallet=WALLET,
        side="buy",
        in_mint=None,
        out_mint=MINT_OUT,
        in_decimals=9,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
    )

    assert fill.receipt["in_raw"] == 1_000_000
    assert fill.status == "filled"


def test_a_native_sol_buy_of_exactly_the_approval_with_a_created_ata_is_booked() -> None:
    # Creating the output ATA costs rent; it is held as the new account's balance, not
    # spent on the swap, so it is added back like the fee.
    fill = fill_from_receipt(
        sol_buy_receipt(swap=1_000_000, ata_created=True),
        order_id="order-sol-2",
        wallet=WALLET,
        side="buy",
        in_mint=None,
        out_mint=MINT_OUT,
        in_decimals=9,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
        ata_created=True,
    )

    assert fill.receipt["in_raw"] == 1_000_000


def test_one_lamport_over_the_approval_is_refused() -> None:
    with pytest.raises(ReceiptExceedsOrder) as caught:
        fill_from_receipt(
            sol_buy_receipt(swap=1_000_001),
            order_id="order-sol-3",
            wallet=WALLET,
            side="buy",
            in_mint=None,
            out_mint=MINT_OUT,
            in_decimals=9,
            out_decimals=9,
            max_in_raw=1_000_000,
            min_out_raw=1,
            out_price_usd=Decimal("1"),
            sol_price_usd=SOL_PRICE,
        )

    assert caught.value.code == "RECEIPT_EXCEEDS_ORDER"


def test_the_network_fee_is_priced_in_usd_for_a_token_output() -> None:
    fill = fill_from_receipt(
        buy_receipt(fee=5000),
        order_id="order-fee-1",
        wallet=WALLET,
        side="buy",
        in_mint=MINT_IN,
        out_mint=MINT_OUT,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=Decimal("200"),
    )

    # 5000 lamports = 0.000005 SOL at $200 is $0.001. A fee is never left at zero.
    assert fill.fee_usd == Decimal("0.001")


def test_the_network_fee_is_priced_in_usd_for_a_sol_output() -> None:
    document = receipt(
        pre_tokens=[token_balance("in", MINT_IN, "1000000", 6)],
        post_tokens=[token_balance("in", MINT_IN, "0", 6)],
        pre_sol=1_000_000_000,
        post_sol=1_002_000_000,
        fee=5000,
    )

    fill = fill_from_receipt(
        document,
        order_id="order-fee-2",
        wallet=WALLET,
        side="sell",
        in_mint=MINT_IN,
        out_mint=None,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=Decimal("200"),
    )

    assert fill.fee_usd == Decimal("0.001")


def test_a_receipt_for_another_fee_payer_is_refused() -> None:
    # Balances[0] belongs to the fee payer; reading it for another account would price
    # this wallet's SOL input from someone else's balance.
    document = buy_receipt(fee_payer="Stranger11111111111111111111111111111111111")

    with pytest.raises(ReceiptUnreadable) as caught:
        fill_from_receipt(
            document,
            order_id="order-payer",
            wallet=WALLET,
            side="buy",
            in_mint=MINT_IN,
            out_mint=MINT_OUT,
            in_decimals=6,
            out_decimals=9,
            max_in_raw=1_000_000,
            min_out_raw=1,
            out_price_usd=Decimal("1"),
            sol_price_usd=SOL_PRICE,
        )

    assert caught.value.code == "RECONCILIATION_FAILED"


def test_a_mint_held_in_two_token_accounts_is_summed() -> None:
    document = buy_receipt(
        pre_tokens=[
            token_balance("a", MINT_IN, "600", 6),
            token_balance("b", MINT_IN, "400", 6),
        ],
        post_tokens=[
            token_balance("a", MINT_IN, "0", 6),
            token_balance("b", MINT_IN, "0", 6),
            token_balance("out", MINT_OUT, "500", 9),
        ],
    )

    fill = fill_from_receipt(
        document,
        order_id="order-sum",
        wallet=WALLET,
        side="buy",
        in_mint=MINT_IN,
        out_mint=MINT_OUT,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
    )

    assert fill.receipt["in_raw"] == 1_000


def test_a_failed_transaction_has_no_fill() -> None:
    fill = fill_from_receipt(
        buy_receipt(err={"InstructionError": [0, "Custom"]}),
        order_id="order-4",
        wallet=WALLET,
        side="buy",
        in_mint=MINT_IN,
        out_mint=MINT_OUT,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
    )

    assert fill.status == "rejected"
    assert not fill.bookable


def test_a_wrong_direction_delta_is_refused() -> None:
    document = buy_receipt(
        # The input grew (the wallet got more of what it was supposed to spend).
        post_tokens=[
            token_balance("in", MINT_IN, "1000500", 6),
            token_balance("out", MINT_OUT, "500", 9),
        ],
    )

    with pytest.raises(ReceiptExceedsOrder) as caught:
        fill_from_receipt(
            document,
            order_id="order-5",
            wallet=WALLET,
            side="buy",
            in_mint=MINT_IN,
            out_mint=MINT_OUT,
            in_decimals=6,
            out_decimals=9,
            max_in_raw=1_000_000,
            min_out_raw=1,
            out_price_usd=Decimal("1"),
            sol_price_usd=SOL_PRICE,
        )

    assert caught.value.code == "RECEIPT_EXCEEDS_ORDER"


def test_a_receipt_over_the_approval_is_refused() -> None:
    with pytest.raises(ReceiptExceedsOrder) as caught:
        fill_from_receipt(
            buy_receipt(),
            order_id="order-6",
            wallet=WALLET,
            side="buy",
            in_mint=MINT_IN,
            out_mint=MINT_OUT,
            in_decimals=6,
            out_decimals=9,
            max_in_raw=999_999,
            min_out_raw=1,
            out_price_usd=Decimal("1"),
            sol_price_usd=SOL_PRICE,
        )

    assert caught.value.code == "RECEIPT_EXCEEDS_ORDER"


def test_a_missing_field_is_unknown_never_zero() -> None:
    document = buy_receipt()
    del document["result"]["meta"]["postTokenBalances"]

    with pytest.raises(ReceiptUnreadable) as caught:
        fill_from_receipt(
            document,
            order_id="order-7",
            wallet=WALLET,
            side="buy",
            in_mint=MINT_IN,
            out_mint=MINT_OUT,
            in_decimals=6,
            out_decimals=9,
            max_in_raw=1_000_000,
            min_out_raw=1,
            out_price_usd=Decimal("1"),
            sol_price_usd=SOL_PRICE,
        )

    assert caught.value.code == "RECONCILIATION_FAILED"


def test_a_null_result_is_unreadable_not_a_zero_fill() -> None:
    with pytest.raises(ReceiptUnreadable):
        fill_from_receipt(
            {"jsonrpc": "2.0", "id": 1, "result": None},
            order_id="order-8",
            wallet=WALLET,
            side="buy",
            in_mint=MINT_IN,
            out_mint=MINT_OUT,
            in_decimals=6,
            out_decimals=9,
            max_in_raw=1_000_000,
            min_out_raw=1,
            out_price_usd=Decimal("1"),
            sol_price_usd=SOL_PRICE,
        )


def test_another_owner_s_token_account_is_ignored() -> None:
    document = buy_receipt(
        pre_tokens=[
            token_balance("in", MINT_IN, "1000000", 6),
            token_balance("stranger", MINT_IN, "7000000", 6, owner="Stranger"),
        ],
        post_tokens=[
            token_balance("in", MINT_IN, "0", 6),
            token_balance("stranger", MINT_IN, "0", 6, owner="Stranger"),
            token_balance("out", MINT_OUT, "500", 9),
        ],
    )

    fill = fill_from_receipt(
        document,
        order_id="order-9",
        wallet=WALLET,
        side="buy",
        in_mint=MINT_IN,
        out_mint=MINT_OUT,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
    )

    assert fill.receipt["in_raw"] == 1_000_000


def test_native_sol_as_the_input_books_a_fill() -> None:
    # A buy funded with native SOL: 5_000_000 lamports leave the wallet (fee plus the
    # swap) and 500 raw of a 9-decimal mint arrive.
    document = receipt(
        pre_tokens=[],
        post_tokens=[token_balance("out", MINT_OUT, "500", 9)],
        pre_sol=2_000_000_000,
        post_sol=1_995_000_000,
        fee=5000,
    )

    fill = fill_from_receipt(
        document,
        order_id="order-11",
        wallet=WALLET,
        side="buy",
        in_mint=None,
        out_mint=MINT_OUT,
        in_decimals=9,
        out_decimals=9,
        max_in_raw=5_000_000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
    )

    assert fill.status == "filled"
    assert fill.receipt["in_raw"] == 4_995_000
    assert fill.receipt["out_raw"] == 500


def test_a_receipt_without_a_transaction_status_is_unreadable() -> None:
    document = buy_receipt()
    del document["result"]["meta"]["err"]

    with pytest.raises(ReceiptUnreadable) as caught:
        fill_from_receipt(
            document,
            order_id="order-12",
            wallet=WALLET,
            side="buy",
            in_mint=MINT_IN,
            out_mint=MINT_OUT,
            in_decimals=6,
            out_decimals=9,
            max_in_raw=1_000_000,
            min_out_raw=1,
            out_price_usd=Decimal("1"),
            sol_price_usd=SOL_PRICE,
        )

    assert caught.value.code == "RECONCILIATION_FAILED"


def test_an_ata_rent_charge_is_visible_on_a_sol_output_receipt() -> None:
    # A sell into native SOL: the wallet's lamports rise by the proceeds minus the fee and
    # the rent it paid to create its output ATA, so the booked output adds both back.
    document = receipt(
        pre_tokens=[token_balance("in", MINT_IN, "1000000", 6)],
        post_tokens=[token_balance("in", MINT_IN, "0", 6)],
        pre_sol=1_000_000_000,
        post_sol=1_000_000_000 + 2_000_000 - 2_039_280,
        fee=5000,
    )

    fill = fill_from_receipt(
        document,
        order_id="order-10",
        wallet=WALLET,
        side="sell",
        in_mint=MINT_IN,
        out_mint=None,
        in_decimals=6,
        out_decimals=9,
        max_in_raw=1000000,
        min_out_raw=1,
        out_price_usd=Decimal("1"),
        sol_price_usd=SOL_PRICE,
        ata_created=True,
    )

    assert fill.receipt["ata_created"] is True
    # proceeds - rent + fee + rent: the fee is the only net cost the receipt proves.
    assert fill.receipt["out_raw"] == 2_000_000 + 5000
