# SPDX-License-Identifier: AGPL-3.0-or-later
"""Property tests for ledger-derived performance stats.

The stats are derived from the same ledger projection the account read model uses.
These cases pin that derivation to the journal arithmetic instead of a second formula.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from ezchain_api.services import pnl


def _line(group_id: str, account: str, amount: str, usd: str, at: datetime) -> pnl.LedgerLine:
    return pnl.LedgerLine(
        group_id=group_id,
        account=account,
        amount=Decimal(amount),
        usd_value=Decimal(usd),
        created_at=at,
    )


def _closed_trade_lines(
    *,
    idx: int,
    buy_notional: Decimal,
    sell_notional: Decimal,
    fee: Decimal,
    qty: Decimal,
    start: datetime,
) -> list[pnl.LedgerLine]:
    buy_at = start + timedelta(hours=idx * 2)
    sell_at = buy_at + timedelta(hours=1)
    token = "base:0xabc"
    buy_group = f"b{idx}"
    sell_group = f"s{idx}"
    return [
        _line(buy_group, "cash:USD", "0", str(-(buy_notional + fee)), buy_at),
        _line(buy_group, "fees:USD", "0", str(-fee), buy_at),
        _line(buy_group, f"position:{token}", str(qty), str(buy_notional), buy_at),
        _line(sell_group, "cash:USD", "0", str(sell_notional - fee), sell_at),
        _line(sell_group, "fees:USD", "0", str(-fee), sell_at),
        _line(sell_group, f"position:{token}", str(-qty), str(-buy_notional), sell_at),
        _line(
            sell_group,
            "pnl:realized:USD",
            "0",
            str(sell_notional - buy_notional - fee),
            sell_at,
        ),
    ]


@pytest.mark.parametrize("seed", range(20))
def test_stats_match_ledger_projection(seed: int) -> None:
    rng = random.Random(seed)
    buy = Decimal(rng.randint(1, 50_000)) / Decimal(100)
    sell = Decimal(rng.randint(1, 50_000)) / Decimal(100)
    fee = Decimal(rng.randint(0, 200)) / Decimal(100)
    qty = Decimal(rng.randint(1, 10_000)) / Decimal(1000)
    start = datetime(2026, 1, 1, tzinfo=UTC)

    lines = _closed_trade_lines(
        idx=0, buy_notional=buy, sell_notional=sell, fee=fee, qty=qty, start=start
    )
    projection = pnl.project(lines, marks={("base", "0xabc"): None})
    series = pnl.performance_series(
        lines, marks={("base", "0xabc"): None}, now=start + timedelta(hours=3)
    )
    stats = pnl.performance_stats(projection, series=series)

    net = sell - buy - fee
    assert stats["decided_trades"] == 1
    assert stats["closed_trades"] == 1
    assert stats["expectancy_usd"] == pnl.num(net)

    if net > 0:
        assert stats["avg_win_usd"] == pnl.num(net)
        assert stats["avg_loss_usd"] == "insufficient_data"
        # No losses means the ratio is undefined.
        assert stats["profit_factor"] == "insufficient_data"
        assert stats["win_rate_pct"] == "100"
    elif net < 0:
        assert stats["avg_loss_usd"] == pnl.num(net)
        assert stats["avg_win_usd"] == "insufficient_data"
        # No wins means profit factor is 0 (gross profit 0 over gross loss).
        assert stats["profit_factor"] == "0"
        assert stats["win_rate_pct"] == "0"
    else:
        assert stats["avg_win_usd"] == "insufficient_data"
        assert stats["avg_loss_usd"] == "insufficient_data"
        assert stats["profit_factor"] == "insufficient_data"
        # A breakeven close has no direction, so there is no win rate to report.
        assert stats["win_rate_pct"] is None

    assert stats["avg_hold_time_seconds"] == "3600"


def test_stats_insufficient_when_no_closed_trades() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    lines = [
        _line("g1", "cash:USD", "0", "-100", start),
        _line("g1", "fees:USD", "0", "-1", start),
        _line("g1", "position:base:0xabc", "1", "99", start),
    ]
    projection = pnl.project(lines, marks={("base", "0xabc"): Decimal("120")})
    series = pnl.performance_series(
        lines, marks={("base", "0xabc"): Decimal("120")}, now=start + timedelta(hours=1)
    )
    stats = pnl.performance_stats(projection, series=series)

    assert stats["decided_trades"] == 0
    assert stats["win_rate_pct"] is None
    assert stats["profit_factor"] == "insufficient_data"
    assert stats["expectancy_usd"] == "insufficient_data"
    assert stats["avg_win_usd"] == "insufficient_data"
    assert stats["avg_loss_usd"] == "insufficient_data"
    assert stats["avg_hold_time_seconds"] == "insufficient_data"
    assert stats["sharpe_ratio"] == "insufficient_data"


def test_win_rate_follows_the_requested_window() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    lines = _closed_trade_lines(
        idx=0,
        buy_notional=Decimal("100"),
        sell_notional=Decimal("110"),
        fee=Decimal("1"),
        qty=Decimal("2"),
        start=start,
    ) + _closed_trade_lines(
        idx=1,
        buy_notional=Decimal("100"),
        sell_notional=Decimal("90"),
        fee=Decimal("1"),
        qty=Decimal("2"),
        start=start,
    )
    projection = pnl.project(lines, marks={("base", "0xabc"): None})
    now = start + timedelta(hours=5)

    # All history: one win and one loss decide half of the closes.
    assert pnl.performance_stats(projection, window=None, now=now)["win_rate_pct"] == "50"
    # The last three hours hold only the second (losing) close.
    windowed = pnl.performance_stats(projection, window="3h", now=now)
    assert windowed["closed_trades"] == 1
    assert windowed["win_rate_pct"] == "0"


def test_hold_time_is_fifo_from_ledger_groups() -> None:
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    lines = _closed_trade_lines(
        idx=0,
        buy_notional=Decimal("100"),
        sell_notional=Decimal("110"),
        fee=Decimal("1"),
        qty=Decimal("2"),
        start=start,
    )
    projection = pnl.project(lines, marks={("base", "0xabc"): None})
    stats = pnl.performance_stats(projection, series=None)
    assert stats["avg_hold_time_seconds"] == "3600"
