# SPDX-License-Identifier: AGPL-3.0-or-later
"""Property tests for the append-only ledger.

Hypothesis and Schemathesis are not installed or pinned in this repository, so these are
seeded random walks: every seed is a deterministic case, replayable from its number. The
assertions check the invariants themselves, not a second copy of the journal arithmetic.
"""

from __future__ import annotations

import random
from dataclasses import replace
from decimal import Decimal

import pytest

from ezchain_core import (
    BOOK_LIVE,
    BOOK_PAPER,
    LedgerEntry,
    LedgerError,
    LedgerTamperedError,
    assert_balanced,
    book_for_mode,
    buy_entries,
    position_account,
    replay_balances,
    replay_position,
    seal_entries,
    sell_entries,
    verify_seal,
)
from ezchain_core.execution import Fill, journal_from_fill
from ezchain_core.money import MONEY_QUANTUM, percent_cap, ratio_to_bps, to_minor_units
from ezchain_core.risk import RiskLimits, size_reasons
from ezchain_core.trade_policy import preview_size

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"
ACCOUNT = position_account(CHAIN, TOKEN)


def _quantity(rng: random.Random) -> Decimal:
    return Decimal(rng.randint(1, 10_000)) / Decimal(10 ** rng.randint(0, 6))


def _price(rng: random.Random) -> Decimal:
    return Decimal(rng.randint(1, 10_000)) / Decimal(100)


@pytest.mark.parametrize("seed", range(20))
def test_every_random_journal_balances_to_the_minor_unit(seed: int) -> None:
    rng = random.Random(seed)
    tape: list[LedgerEntry] = []
    for _step in range(40):
        quantity = _quantity(rng)
        price = _price(rng)
        fee_bps = rng.choice([0, 1, 5, 30, 100])
        if rng.random() < 0.55:
            entries = buy_entries(
                chain=CHAIN,
                token_address=TOKEN,
                quantity=quantity,
                price_usd=price,
                fee_bps=fee_bps,
            )
        else:
            entries = sell_entries(
                chain=CHAIN,
                token_address=TOKEN,
                quantity=quantity,
                price_usd=price,
                avg_cost_usd=_price(rng),
                fee_bps=fee_bps,
            )
        assert_balanced(entries)
        assert sum(to_minor_units(entry.usd_value) for entry in entries) == 0
        assert sum(balance.usd_minor for balance in replay_balances(entries)) == 0
        tape.extend(entries)

    # The same identity holds for the whole tape, not only for each order group.
    assert sum(balance.usd_minor for balance in replay_balances(tape)) == 0
    seal = seal_entries(tape)
    verify_seal(tape, seal)
    assert seal_entries(tape) == seal


def test_a_transaction_that_does_not_balance_is_refused() -> None:
    entries = buy_entries(
        chain=CHAIN,
        token_address=TOKEN,
        quantity=Decimal("10"),
        price_usd=Decimal("2"),
        fee_bps=30,
    )
    broken = list(entries)
    broken[0] = replace(broken[0], usd_value=broken[0].usd_value + Decimal("0.00000001"))
    with pytest.raises(LedgerError, match="does not balance"):
        assert_balanced(broken)
    with pytest.raises(LedgerTamperedError):
        verify_seal(broken, seal_entries(entries))


@pytest.mark.parametrize("seed", range(12))
def test_position_equals_the_sum_of_its_fills(seed: int) -> None:
    rng = random.Random(seed)
    held = Decimal(0)
    expected = Decimal(0)
    entries: list[LedgerEntry] = []
    buy_count = 0
    sell_count = 0

    for step in range(30):
        price = _price(rng)
        if held == 0 or rng.random() < 0.6:
            side = "buy"
            quantity = Decimal(rng.randint(1, 5000)) / Decimal(10 ** rng.randint(0, 4))
        else:
            side = "sell"
            quantity = (held * Decimal(str(rng.uniform(0.05, 0.6)))).quantize(
                Decimal("0.000000000001")
            )
        if quantity <= 0:
            continue
        fill = Fill(
            order_id=f"o-{seed}-{step}",
            side=side,
            quantity=quantity,
            price_usd=price,
            notional_usd=quantity * price,
            fee_usd=Decimal("0.01"),
            status="filled",
        )
        journal = journal_from_fill(fill, chain=CHAIN, token_address=TOKEN, avg_cost_usd=price)
        entries.extend(journal.entries)
        if side == "buy":
            expected += quantity
            buy_count += 1
        else:
            expected -= quantity
            sell_count += 1
        held = expected
        assert expected >= 0

    position_entries = [entry for entry in entries if entry.account == ACCOUNT]
    replayed, _cost = replay_position(position_entries)
    assert replayed == expected
    balance = next(item for item in replay_balances(entries) if item.account == ACCOUNT)
    assert balance.amount == expected
    assert buy_count > 0 and sell_count > 0
    assert sum(item.usd_minor for item in replay_balances(entries)) == 0


@pytest.mark.parametrize("seed", range(8))
def test_a_paper_read_never_sums_a_live_row(seed: int) -> None:
    """The book is a partition: the same account name in both books stays two totals.

    Every trading scenario here is written to both books independently. A read scoped to
    one book must return only that book's rows, so its cash and position can never be the
    sum of the two; the seal must also tell the books apart, or a row moved from paper to
    live would keep the same head.
    """
    paper_rng = random.Random(seed)
    live_rng = random.Random(seed + 1000)
    paper: list[LedgerEntry] = []
    live: list[LedgerEntry] = []
    for _step in range(20):
        for rng, book, tape in (
            (paper_rng, BOOK_PAPER, paper),
            (live_rng, BOOK_LIVE, live),
        ):
            entries = buy_entries(
                chain=CHAIN,
                token_address=TOKEN,
                quantity=_quantity(rng),
                price_usd=_price(rng),
                fee_bps=rng.choice([0, 30]),
            )
            assert_balanced(entries)
            tape.extend(replace(entry, book=book) for entry in entries)

    mixed = paper + live
    paper_totals = {item.account: item.usd_minor for item in replay_balances(paper)}
    live_totals = {item.account: item.usd_minor for item in replay_balances(live)}
    mixed_totals = {item.account: item.usd_minor for item in replay_balances(mixed)}

    # Both books carry a balance on the same account names, so a mixed read is different
    # from either single-book read rather than equal to it.
    assert ACCOUNT in paper_totals and ACCOUNT in live_totals
    assert mixed_totals[ACCOUNT] == paper_totals[ACCOUNT] + live_totals[ACCOUNT]
    assert paper_totals[ACCOUNT] != mixed_totals[ACCOUNT]
    assert sum(paper_totals.values()) == 0 and sum(live_totals.values()) == 0

    paper_position = [
        entry for entry in mixed if entry.book == BOOK_PAPER and entry.account == ACCOUNT
    ]
    live_position = [
        entry for entry in mixed if entry.book == BOOK_LIVE and entry.account == ACCOUNT
    ]
    assert (
        replay_position(paper_position)[0]
        == replay_position([entry for entry in paper if entry.account == ACCOUNT])[0]
    )
    assert replay_position(live_position)[0] != replay_position(paper_position)[0]

    # A paper entry relabelled live is a different tape, not the same one renamed.
    assert seal_entries(mixed) != seal_entries(paper)
    assert seal_entries(mixed) != seal_entries(live)


def test_the_book_is_derived_from_the_mode_and_never_chosen() -> None:
    assert book_for_mode("paper") == BOOK_PAPER
    assert book_for_mode("live") == BOOK_LIVE
    for unknown in ("testnet", "", "PAPER", "both"):
        with pytest.raises(LedgerError):
            book_for_mode(unknown)


@pytest.mark.parametrize("seed", range(12))
def test_the_equity_cap_has_one_arithmetic_path(seed: int) -> None:
    """The gate, the preview and the resolver use the same floored share of equity.

    A bare ``equity * ratio`` is rounded at the ambient context and a half-even ceiling can
    land above the fraction it came from; either makes the gate refuse the size the preview
    and resolver just chose. This pins the shared helper at its boundary: the cap itself
    passes, one minor unit above it does not.
    """
    rng = random.Random(seed)
    for _ in range(40):
        equity = Decimal(rng.randint(1, 10**12)) / Decimal(10 ** rng.randint(0, 8))
        ratio = Decimal(rng.randint(1, 9_999)) / Decimal(10_000)
        cap = percent_cap(equity, ratio)

        limits = RiskLimits(
            min_order_usd=Decimal(0),
            max_order_usd=max(cap * 2, Decimal("1")),
            max_order_pct_of_equity=ratio,
        )
        at_cap = [str(reason) for reason in size_reasons(cap, limits, equity)]
        above = [str(reason) for reason in size_reasons(cap + MONEY_QUANTUM, limits, equity)]
        assert "SIZE_ABOVE_MAX" not in at_cap
        assert "SIZE_ABOVE_MAX" in above

        preview = preview_size("mid", cap, equity)
        assert preview.percent_cap_usd == percent_cap(
            equity, preview.limits.max_order_pct_of_equity
        )


def test_the_slippage_ratio_is_converted_to_basis_points_once() -> None:
    assert ratio_to_bps(Decimal("0.01")) == Decimal("100")
    assert ratio_to_bps(Decimal("0.0000404")) == Decimal("0.404")
    assert ratio_to_bps(Decimal("-0.00099")) == Decimal("-9.9")
