# SPDX-License-Identifier: AGPL-3.0-or-later
"""Effect binding: the simulated balance diffs must stay inside the approval (L2, #892).

The fixtures are constructed account diffs with obviously-invalid key bytes; no key,
funded address or live transaction is involved.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from ezchain_adapters.chains.effect import (
    EffectViolation,
    check_effect,
    effect_notional,
    wallet_effect,
)

WALLET = "Wallet111111111111111111111111111111111111111"
IN = "MintIn11111111111111111111111111111111111111"
OUT = "MintOut1111111111111111111111111111111111111"


def sol(pre: int, post: int, owner: str = WALLET) -> dict:
    return {
        "account": "sol-account",
        "owner": owner,
        "mint": None,
        "pre": pre,
        "post": post,
        "decimals": 9,
    }


def token(
    pre: int, post: int, mint: str = IN, decimals: int = 6, owner: str = WALLET, account: str = "ta"
) -> dict:
    return {
        "account": account,
        "owner": owner,
        "mint": mint,
        "pre": pre,
        "post": post,
        "decimals": decimals,
    }


def buy_diffs() -> list[dict]:
    return [
        sol(2_000_000_000, 1_999_995_000),  # the 5_000 fee only
        token(1_000_000, 0, IN, 6),
        token(0, 500, OUT, 9, account="out-ta"),
    ]


def buy_effect(**overrides: object):
    kwargs: dict = {
        "wallet": WALLET,
        "in_mint": IN,
        "out_mint": OUT,
        "in_decimals": 6,
        "out_decimals": 9,
        "fee_lamports": 5_000,
        "priority_fee_lamports": 0,
    }
    kwargs.update(overrides)
    return wallet_effect(buy_diffs(), **kwargs)  # type: ignore[arg-type]


def test_a_buy_reads_what_it_spent_and_received() -> None:
    effect = buy_effect()

    assert effect.spent_raw == 1_000_000
    assert effect.received_raw == 500
    assert effect.spent() == Decimal("1")
    assert effect.received() == Decimal("500") / Decimal(10**9)
    assert effect.priority_fee_lamports == 0


def test_the_four_bounds_pass_inside_the_approval() -> None:
    check_effect(buy_effect(), max_in_raw=1_000_000, min_out_raw=500, max_priority_fee_lamports=0)


def test_spending_over_the_approval_is_refused() -> None:
    with pytest.raises(EffectViolation):
        check_effect(buy_effect(), max_in_raw=999_999, min_out_raw=0, max_priority_fee_lamports=0)


def test_receiving_under_the_floor_is_refused() -> None:
    with pytest.raises(EffectViolation):
        check_effect(
            buy_effect(), max_in_raw=1_000_000, min_out_raw=501, max_priority_fee_lamports=0
        )


def test_a_priority_fee_over_the_cap_is_refused() -> None:
    diffs = buy_diffs()
    diffs[0] = sol(2_000_000_000, 1_994_995_000)  # 5_000 fee + 5_000_000 priority
    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=IN,
        out_mint=OUT,
        in_decimals=6,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=5_000_000,
    )

    with pytest.raises(EffectViolation) as caught:
        check_effect(
            effect, max_in_raw=1_000_000, min_out_raw=500, max_priority_fee_lamports=1_000_000
        )

    assert "priority fee" in str(caught.value)


def test_an_unapproved_account_decreasing_is_refused() -> None:
    diffs = buy_diffs() + [token(10, 0, mint="MintOther", account="other-ta")]

    with pytest.raises(EffectViolation) as caught:
        wallet_effect(
            diffs,
            wallet=WALLET,
            in_mint=IN,
            out_mint=OUT,
            in_decimals=6,
            out_decimals=9,
            fee_lamports=5_000,
            priority_fee_lamports=0,
        )

    assert "did not spend" in str(caught.value)


def test_a_stranger_s_account_is_ignored() -> None:
    diffs = buy_diffs() + [token(10, 0, mint="MintOther", owner="Stranger", account="stranger-ta")]

    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=IN,
        out_mint=OUT,
        in_decimals=6,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=0,
    )

    assert effect.spent_raw == 1_000_000


def test_two_token_accounts_of_one_mint_add_up() -> None:
    diffs = [
        sol(2_000_000_000, 1_999_995_000),
        token(400_000, 0, IN, 6, account="a1"),
        token(600_000, 0, IN, 6, account="a2"),
        token(0, 500, OUT, 9, account="out-ta"),
    ]

    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=IN,
        out_mint=OUT,
        in_decimals=6,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=0,
    )

    assert effect.spent_raw == 1_000_000


def test_native_sol_out_adds_the_fee_back() -> None:
    diffs = [
        sol(2_000_000_000, 2_000_002_000),  # +2_000 lamports
        token(1_000_000, 0, IN, 6),
    ]

    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=IN,
        out_mint=None,
        in_decimals=6,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=0,
    )

    assert effect.received_raw == 2_000 + 5_000


def test_a_missing_amount_is_unreadable_not_zero() -> None:
    diffs = buy_diffs()
    del diffs[1]["post"]

    with pytest.raises(EffectViolation):
        wallet_effect(
            diffs,
            wallet=WALLET,
            in_mint=IN,
            out_mint=OUT,
            in_decimals=6,
            out_decimals=9,
            fee_lamports=5_000,
            priority_fee_lamports=0,
        )


def test_a_float_amount_is_refused() -> None:
    diffs = buy_diffs()
    diffs[1]["post"] = 0.0

    with pytest.raises(EffectViolation):
        wallet_effect(
            diffs,
            wallet=WALLET,
            in_mint=IN,
            out_mint=OUT,
            in_decimals=6,
            out_decimals=9,
            fee_lamports=5_000,
            priority_fee_lamports=0,
        )


def test_a_wrong_direction_is_refused() -> None:
    diffs = [
        sol(2_000_000_000, 2_000_000_000),
        token(0, 1_000_000, IN, 6),
        token(0, 500, OUT, 9, account="o"),
    ]

    with pytest.raises(EffectViolation):
        wallet_effect(
            diffs,
            wallet=WALLET,
            in_mint=IN,
            out_mint=OUT,
            in_decimals=6,
            out_decimals=9,
            fee_lamports=5_000,
            priority_fee_lamports=0,
        )


def test_a_priority_fee_on_a_sol_output_is_still_capped() -> None:
    # A token -> native-SOL sell: the wallet's lamports rise by the proceeds minus the
    # 5_000 fee and 5_000_000 priority fee, so the fee is checked on its own and is not
    # lost to a positive net delta.
    diffs = [
        sol(2_000_000_000, 2_000_000_000 + 8_000_000 - 5_000 - 5_000_000),
        token(1_000_000, 0, IN, 6),
    ]
    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=IN,
        out_mint=None,
        in_decimals=6,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=5_000_000,
    )

    with pytest.raises(EffectViolation) as caught:
        check_effect(
            effect, max_in_raw=1_000_000, min_out_raw=1, max_priority_fee_lamports=1_000_000
        )

    assert "priority fee" in str(caught.value)


def test_a_sol_input_compares_the_swap_amount_not_the_network_costs() -> None:
    # A SOL -> token buy at exactly the approved amount: 10_000_000 lamports of input
    # plus the 5_000 fee and a 1_000 priority fee leave the wallet.
    diffs = [
        sol(2_000_000_000, 2_000_000_000 - 10_000_000 - 5_000 - 1_000),
        token(0, 500, OUT, 9, account="out-ta"),
    ]
    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=None,
        out_mint=OUT,
        in_decimals=9,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=1_000,
    )

    check_effect(effect, max_in_raw=10_000_000, min_out_raw=500, max_priority_fee_lamports=1_000)
    assert effect.spent_raw == 10_000_000


def test_a_sol_input_one_lamport_over_the_approval_is_refused() -> None:
    # SOL -> token: one lamport of swap input beyond the approval, on top of the costs.
    diffs = [
        sol(2_000_000_000, 2_000_000_000 - 10_000_001 - 5_000 - 1_000),
        token(0, 500, OUT, 9, account="out-ta"),
    ]
    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=None,
        out_mint=OUT,
        in_decimals=9,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=1_000,
    )

    with pytest.raises(EffectViolation):
        check_effect(
            effect, max_in_raw=10_000_000, min_out_raw=500, max_priority_fee_lamports=1_000
        )


def test_a_sol_output_is_compared_with_the_floor_at_the_bound() -> None:
    # token -> SOL: 8_000_000 lamports of proceeds, after the fee and the priority fee.
    diffs = [
        sol(2_000_000_000, 2_000_000_000 + 8_000_000 - 5_000),
        token(1_000_000, 0, IN, 6),
    ]
    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=IN,
        out_mint=None,
        in_decimals=6,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=0,
    )

    check_effect(effect, max_in_raw=1_000_000, min_out_raw=8_000_000, max_priority_fee_lamports=0)
    with pytest.raises(EffectViolation):
        check_effect(
            effect, max_in_raw=1_000_000, min_out_raw=8_000_001, max_priority_fee_lamports=0
        )


def test_a_priority_fee_on_a_sol_output_is_not_taken_from_the_proceeds() -> None:
    # The wallet gained proceeds - fee - priority, so the swap's output is the gain
    # plus both costs, exactly as a token output is its gross raw amount.
    diffs = [
        sol(2_000_000_000, 2_000_000_000 + 8_000_000 - 5_000 - 1_000),
        token(1_000_000, 0, IN, 6),
    ]
    effect = wallet_effect(
        diffs,
        wallet=WALLET,
        in_mint=IN,
        out_mint=None,
        in_decimals=6,
        out_decimals=9,
        fee_lamports=5_000,
        priority_fee_lamports=1_000,
    )

    assert effect.received_raw == 8_000_000
    check_effect(
        effect, max_in_raw=1_000_000, min_out_raw=8_000_000, max_priority_fee_lamports=1_000
    )


def test_the_notional_is_the_received_amount_priced() -> None:
    effect = buy_effect()

    assert effect_notional(effect, Decimal("2")) == effect.received() * Decimal("2")
