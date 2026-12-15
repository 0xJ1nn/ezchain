# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reconciliation read model: clean accounts pass, persisted corruption is reported."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from ezchain_api.models import (
    LedgerEntryRow,
    MarketSnapshotRow,
    PaperFillRow,
    PaperOrderRow,
    StrategyRow,
    StrategyRunRow,
    new_id,
)
from ezchain_api.schemas import ReconciliationOut
from ezchain_api.services import paper
from ezchain_api.services.reconciliation import reconciliation

from .conftest import CHAIN, TOKEN, make_request, make_settings, make_snapshot, place

MINOR_UNIT = Decimal("0.00000001")

NEW_CHECK_IDS = {
    "ledger.seal",
    "genesis.accounted_once",
    "ledger.groups_linked",
    "strategy.runs_linked",
    "positions.fills_match",
    "fills.ledger_values_match",
    "equity.identity",
}
EXISTING_CHECK_IDS = {
    "ledger.groups_balanced",
    "cash.fills_match",
    "cash.non_negative",
    "positions.non_negative",
    "fills.orphaned",
    "orders.filled_single_fill",
}


def _checks(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(check["id"]): check for check in report["checks"]}


def _buy(session: Session, settings, dex, jupiter, *, amount_usd: str = "100") -> PaperOrderRow:
    dex.set(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    order = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(amount_usd=amount_usd, key=f"recon-{new_id()}"),
    )
    assert order.status == "filled"
    return order


def test_clean_genesis_account_is_ok(session: Session, settings) -> None:
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)

    report = reconciliation(session)

    assert report["ok"] is True
    assert {check["id"] for check in report["checks"]} == EXISTING_CHECK_IDS | NEW_CHECK_IDS
    checks = _checks(report)
    assert checks["genesis.accounted_once"]["ok"] is True
    assert "10000" in checks["genesis.accounted_once"]["detail"]
    totals = report["totals"]
    assert totals["genesis_usd"] == "10000"
    assert totals["cash_usd"] == "10000"
    assert totals["fills_cash_usd"] == "10000"
    assert totals["open_positions"] == 0
    assert totals["fills"] == 0
    assert totals["quote_kinds"] == {}


def test_buy_and_sell_reconcile_and_counts_quote_kinds(
    session: Session, settings, dex, jupiter
) -> None:
    dex.set(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    place(session, settings, dex, jupiter, make_request(amount_usd="200", key="recon-buy"))
    dex.set(make_snapshot(price=Decimal("2500"), liquidity=Decimal("500000")))
    place(
        session,
        settings,
        dex,
        jupiter,
        make_request(side="sell", amount_usd="100", key="recon-sell"),
    )

    report = reconciliation(session)

    assert report["ok"] is True
    checks = _checks(report)
    assert checks["ledger.groups_balanced"]["ok"] is True
    assert checks["ledger.groups_linked"]["ok"] is True
    assert checks["positions.fills_match"]["ok"] is True
    assert checks["fills.ledger_values_match"]["ok"] is True
    assert checks["equity.identity"]["ok"] is True
    totals = report["totals"]
    assert totals["fills"] == 2
    assert totals["filled_orders"] == 2
    assert totals["open_positions"] == 1
    assert totals["orphan_fills"] == 0
    assert totals["quote_kinds"] == {"paper_mark": 2}
    account = paper.account_snapshot(session)
    assert Decimal(totals["cash_usd"]) == Decimal(account["cash_usd"])
    assert Decimal(totals["fills_cash_usd"]) == Decimal(account["cash_usd"])
    assert totals["genesis_usd"] == "10000"


def test_fill_cash_flow_mismatch_is_reported(session: Session, settings, dex, jupiter) -> None:
    _buy(session, settings, dex, jupiter)

    # Corrupt only the fill notional: the journal and order/fill counts stay sound, so
    # the independent genesis+fills projection and the fill/journal leg comparison both
    # catch the divergence.
    fill = session.scalar(select(PaperFillRow))
    assert fill is not None
    fill.notional_usd = Decimal("101")
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert report["ok"] is False
    assert checks["cash.fills_match"]["ok"] is False
    assert checks["fills.ledger_values_match"]["ok"] is False
    assert checks["ledger.groups_balanced"]["ok"] is True
    assert checks["fills.orphaned"]["ok"] is True
    assert checks["orders.filled_single_fill"]["ok"] is True
    totals = report["totals"]
    assert totals["cash_usd"] == "9899.7"
    assert totals["fills_cash_usd"] == "9898.7"


def test_unbalanced_group_orphan_fill_and_missing_fill_are_reported(
    session: Session, settings, dex, jupiter
) -> None:
    _buy(session, settings, dex, jupiter)

    # A filled order with no fill at all.
    session.add(
        PaperOrderRow(
            id="order-without-fill",
            idempotency_key="missing-fill",
            chain="ethereum",
            token_address="0x0000000000000000000000000000000000000abc",
            side="buy",
            amount_usd=Decimal("10"),
            status="filled",
        )
    )
    # A fill whose order does not exist.
    session.add(
        PaperFillRow(
            id="orphan-fill",
            order_id="does-not-exist",
            chain="ethereum",
            token_address="0x0000000000000000000000000000000000000abc",
            side="buy",
            quantity=Decimal("1"),
            price_usd=Decimal("10"),
            notional_usd=Decimal("10"),
            fee_usd=Decimal("0"),
            quote_kind="paper_mark",
        )
    )
    # A journal group that does not sum to zero.
    session.add(
        LedgerEntryRow(
            id="drifting-entry",
            group_id="drift-group",
            account="cash:USD",
            asset="USD",
            amount=Decimal("1"),
            usd_value=Decimal("1"),
            kind="drift",
        )
    )
    session.commit()

    report = reconciliation(session)

    assert report["ok"] is False
    checks = _checks(report)
    assert checks["ledger.groups_balanced"]["ok"] is False
    assert "drift-group" in str(checks["ledger.groups_balanced"]["detail"])
    assert checks["fills.orphaned"]["ok"] is False
    assert checks["orders.filled_single_fill"]["ok"] is False
    assert checks["ledger.groups_linked"]["ok"] is False
    assert "drift-group" in checks["ledger.groups_linked"]["detail"]
    assert "does-not-exist" in checks["ledger.groups_linked"]["detail"]
    assert checks["fills.ledger_values_match"]["ok"] is False
    totals = report["totals"]
    assert totals["orphan_fills"] == 1
    assert totals["filled_orders_without_single_fill"] == 1


def test_balanced_group_without_an_order_or_fill_is_reported(session: Session, settings) -> None:
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    # A balanced group that moves a position against PnL and never
    # touches cash. Group balance and the cash projection both pass; only the link and
    # fill-quantity checks can see it.
    session.add_all(
        [
            LedgerEntryRow(
                id="rogue-position",
                group_id="rogue-adjustment",
                account="position:blast:0xrogue",
                asset="0xrogue",
                amount=Decimal("2"),
                usd_value=Decimal("20"),
                kind="buy",
            ),
            LedgerEntryRow(
                id="rogue-pnl",
                group_id="rogue-adjustment",
                account="pnl:realized:USD",
                asset="USD",
                amount=Decimal("-20"),
                usd_value=Decimal("-20"),
                kind="pnl",
            ),
        ]
    )
    session.commit()

    report = reconciliation(session)

    assert report["ok"] is False
    checks = _checks(report)
    assert checks["ledger.groups_balanced"]["ok"] is True
    assert checks["cash.fills_match"]["ok"] is True
    assert checks["ledger.groups_linked"]["ok"] is False
    assert "rogue-adjustment" in checks["ledger.groups_linked"]["detail"]
    assert checks["positions.fills_match"]["ok"] is False
    assert "position:blast:0xrogue" in checks["positions.fills_match"]["detail"]


def _corrupt_missing_group(session: Session) -> dict[str, str]:
    order = session.scalar(select(PaperOrderRow))
    assert order is not None
    session.execute(delete(LedgerEntryRow).where(LedgerEntryRow.group_id == order.id))
    return {
        "ledger.groups_linked": order.id,
        "fills.ledger_values_match": order.id,
    }


def _corrupt_duplicated_group(session: Session) -> dict[str, str]:
    order = session.scalar(select(PaperOrderRow))
    fill = session.scalar(select(PaperFillRow))
    assert order is not None and fill is not None
    rows = list(session.scalars(select(LedgerEntryRow).where(LedgerEntryRow.group_id == order.id)))
    assert rows
    for row in rows:
        session.add(
            LedgerEntryRow(
                id=new_id(),
                group_id=row.group_id,
                account=row.account,
                asset=row.asset,
                amount=row.amount,
                usd_value=row.usd_value,
                kind=row.kind,
                created_at=row.created_at,
            )
        )
    return {
        "ledger.groups_linked": order.id,
        "fills.ledger_values_match": fill.id,
    }


def _corrupt_wrong_sign(session: Session) -> dict[str, str]:
    order = session.scalar(select(PaperOrderRow))
    fill = session.scalar(select(PaperFillRow))
    assert order is not None and fill is not None
    row = session.scalar(
        select(LedgerEntryRow).where(
            LedgerEntryRow.group_id == order.id,
            LedgerEntryRow.account == "cash:USD",
            LedgerEntryRow.kind == "buy",
        )
    )
    assert row is not None
    row.usd_value = -row.usd_value
    return {
        "ledger.groups_balanced": order.id,
        "fills.ledger_values_match": fill.id,
    }


def _corrupt_order_notional(session: Session) -> dict[str, str]:
    order = session.scalar(select(PaperOrderRow))
    assert order is not None
    order.amount_usd = order.amount_usd + Decimal("1")
    return {"ledger.groups_linked": order.id}


def _corrupt_orphan_fill(session: Session) -> dict[str, str]:
    orphan_order_id = new_id()
    fill_id = new_id()
    session.add(
        PaperFillRow(
            id=fill_id,
            order_id=orphan_order_id,
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            quantity=Decimal("1"),
            price_usd=Decimal("10"),
            notional_usd=Decimal("10"),
            fee_usd=Decimal("0"),
            quote_kind="paper_mark",
        )
    )
    return {
        "fills.orphaned": fill_id,
        "ledger.groups_linked": orphan_order_id,
    }


def _corrupt_mismatched_position(session: Session) -> dict[str, str]:
    order = session.scalar(select(PaperOrderRow))
    fill = session.scalar(select(PaperFillRow))
    assert order is not None and fill is not None
    row = session.scalar(
        select(LedgerEntryRow).where(
            LedgerEntryRow.group_id == order.id,
            LedgerEntryRow.account.like("position:%"),
        )
    )
    assert row is not None
    row.amount = row.amount / 2
    return {
        "positions.fills_match": row.account,
        "fills.ledger_values_match": fill.id,
    }


CORRUPTIONS: list[Callable[[Session], dict[str, str]]] = [
    _corrupt_missing_group,
    _corrupt_duplicated_group,
    _corrupt_wrong_sign,
    _corrupt_order_notional,
    _corrupt_orphan_fill,
    _corrupt_mismatched_position,
]


def _corruption_id(fn: Callable[[Session], dict[str, str]]) -> str:
    return fn.__name__.removeprefix("_corrupt_")


@pytest.mark.parametrize("corrupt", CORRUPTIONS, ids=_corruption_id)
def test_one_corrupted_fixture_row_is_reported(
    session: Session, settings, dex, jupiter, corrupt: Callable[[Session], dict[str, str]]
) -> None:
    _buy(session, settings, dex, jupiter)

    expected = corrupt(session)
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert report["ok"] is False
    for check_id, marker in expected.items():
        assert checks[check_id]["ok"] is False, (check_id, checks[check_id])
        assert marker in checks[check_id]["detail"]

    # The endpoint serialises this report through this model; a failing check id must
    # survive the response boundary, not be dropped as an unknown field.
    response = ReconciliationOut.model_validate(report)
    assert response.ok is False
    failed_ids = {check.id for check in response.checks if not check.ok}
    assert set(expected) <= failed_ids


def test_funded_shortfall_reconciles(session: Session, dex, jupiter) -> None:
    # No-risk paper mode funds a buy for its exact cash shortfall through a
    # funding:{order.id} journal group. That group is not an order group, so the link
    # check must accept it while the cash projection still counts its cash leg.
    funded = make_settings(paper_no_risk=True, paper_starting_cash_usd=Decimal("10"))
    dex.set(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    order = place(
        session,
        funded,
        dex,
        jupiter,
        make_request(amount_usd="100", key="recon-funded-shortfall"),
    )

    assert order.status == "filled"
    assert order.reason == "SHORTFALL_FUNDED"
    report = reconciliation(session)

    assert report["ok"] is True
    checks = _checks(report)
    assert checks["ledger.groups_linked"]["ok"] is True
    assert "1 funding groups match a real order" in checks["ledger.groups_linked"]["detail"]
    assert checks["cash.fills_match"]["ok"] is True
    # Starting cash 10, fill 100 plus 0.3 fee: exactly 90.3 was funded, leaving cash 0.
    funding = list(
        session.scalars(
            select(LedgerEntryRow).where(LedgerEntryRow.group_id == f"funding:{order.id}")
        )
    )
    assert sorted((row.account, row.kind) for row in funding) == [
        ("cash:USD", "funding"),
        ("funding:USD", "funding"),
    ]
    assert report["totals"]["cash_usd"] == "0"
    assert report["totals"]["fills_cash_usd"] == "0"


def test_rogue_funding_named_group_is_reported(session: Session, settings) -> None:
    # A balanced group that mimics the funding legs but has no paper order behind it
    # must not be excused by its name. It is an orphan and its cash leg is unproven.
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    session.add_all(
        [
            LedgerEntryRow(
                id="rogue-funding-cash",
                group_id="funding-2",
                account="cash:USD",
                asset="USD",
                amount=Decimal("5000"),
                usd_value=Decimal("5000"),
                kind="funding",
            ),
            LedgerEntryRow(
                id="rogue-funding-leg",
                group_id="funding-2",
                account="funding:USD",
                asset="USD",
                amount=Decimal("-5000"),
                usd_value=Decimal("-5000"),
                kind="funding",
            ),
        ]
    )
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert report["ok"] is False
    assert checks["ledger.groups_balanced"]["ok"] is True
    assert checks["genesis.accounted_once"]["ok"] is True
    assert checks["ledger.groups_linked"]["ok"] is False
    assert "funding-2" in checks["ledger.groups_linked"]["detail"]
    assert checks["cash.fills_match"]["ok"] is False
    assert "15000" in checks["cash.fills_match"]["detail"]


def test_second_genesis_leg_is_reported_even_when_the_books_balance(
    session: Session, settings
) -> None:
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    # A second balanced funding-named journal doubles cash and the genesis equity leg
    # together. The name alone must not excuse it: with no order behind it, the group is
    # an orphan and its cash leg is not part of the projected fill cash flow.
    session.add_all(
        [
            LedgerEntryRow(
                id="funding-cash",
                group_id="funding-2",
                account="cash:USD",
                asset="USD",
                amount=Decimal("5000"),
                usd_value=Decimal("5000"),
                kind="genesis",
            ),
            LedgerEntryRow(
                id="funding-equity",
                group_id="funding-2",
                account="equity:genesis",
                asset="USD",
                amount=Decimal("-5000"),
                usd_value=Decimal("-5000"),
                kind="genesis",
            ),
        ]
    )
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert checks["ledger.groups_balanced"]["ok"] is True
    # The second genesis equity leg also inflates the genesis projection, so the cash
    # projection alone cannot see it; the orphan link check and the genesis check do.
    assert checks["cash.fills_match"]["ok"] is True
    assert checks["ledger.groups_linked"]["ok"] is False
    assert "funding-2" in checks["ledger.groups_linked"]["detail"]
    assert checks["genesis.accounted_once"]["ok"] is False
    assert "counted more than once" in checks["genesis.accounted_once"]["detail"]


def test_missing_genesis_is_reported(session: Session) -> None:
    session.add(
        LedgerEntryRow(
            id="unfunded-cash",
            group_id="unfunded",
            account="cash:USD",
            asset="USD",
            amount=Decimal("10"),
            usd_value=Decimal("10"),
            kind="funding",
        )
    )
    session.commit()

    report = reconciliation(session)

    check = _checks(report)["genesis.accounted_once"]
    assert check["ok"] is False
    assert "no equity:genesis entry" in check["detail"]


def test_equity_identity_fails_closed_on_an_unknown_mark(
    session: Session, settings, dex, jupiter
) -> None:
    _buy(session, settings, dex, jupiter)
    session.execute(delete(MarketSnapshotRow))
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert checks["equity.identity"]["ok"] is False
    detail = checks["equity.identity"]["detail"]
    assert "equity unknown" in detail
    assert "position:blast:0x0000000000000000000000000000000000000abc" in detail
    assert paper.account_snapshot(session)["equity_usd"] is None


def test_equity_identity_uses_the_current_mark(session: Session, settings, dex, jupiter) -> None:
    _buy(session, settings, dex, jupiter)
    snapshot = session.scalar(select(MarketSnapshotRow))
    assert snapshot is not None
    snapshot.price_usd = Decimal("3000")
    session.commit()

    report = reconciliation(session)

    check = _checks(report)["equity.identity"]
    assert check["ok"] is True
    # Cash 9899.7 plus 0.05 tokens at 3000 = 10049.7.
    assert "10049.7" in check["detail"]


def test_negative_cash_and_negative_position_are_reported(session: Session, settings) -> None:
    session.add_all(
        [
            LedgerEntryRow(
                id="negative-cash",
                group_id="negative-group",
                account="cash:USD",
                asset="USD",
                amount=Decimal("-5"),
                usd_value=Decimal("-5"),
                kind="drift",
            ),
            LedgerEntryRow(
                id="negative-position",
                group_id="negative-group",
                account="position:ethereum:0xtoken",
                asset="0xtoken",
                amount=Decimal("-1"),
                usd_value=Decimal("5"),
                kind="drift",
            ),
        ]
    )
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert checks["cash.non_negative"]["ok"] is False
    assert checks["positions.non_negative"]["ok"] is False
    assert report["totals"]["negative_cash"] == 1
    assert report["totals"]["negative_positions"] == 1


def test_one_minor_unit_of_group_drift_is_reported(session: Session) -> None:
    """A group one 1e-8 unit out is a failure: the read model has no epsilon."""
    session.add(
        LedgerEntryRow(
            id="one-minor-drift",
            group_id="tiny-group",
            account="cash:USD",
            asset="USD",
            amount=MINOR_UNIT,
            usd_value=MINOR_UNIT,
            kind="rounding",
        )
    )
    session.commit()

    report = reconciliation(session)
    checks = _checks(report)
    assert checks["ledger.groups_balanced"]["ok"] is False
    assert "tiny-group" in str(checks["ledger.groups_balanced"]["detail"])
    assert session.scalar(select(LedgerEntryRow.id)) == "one-minor-drift"


def test_sub_minor_order_and_fill_notional_is_reported_not_matched(
    session: Session, settings, dex, jupiter
) -> None:
    """A pair that is unrepresentable on *both* sides is a failure, not `None == None`."""
    order = _buy(session, settings, dex, jupiter)
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    assert fill is not None
    off_quantum = MINOR_UNIT / 10
    order.amount_usd = off_quantum
    fill.notional_usd = off_quantum
    session.commit()

    checks = _checks(reconciliation(session))
    assert checks["ledger.groups_linked"]["ok"] is False
    assert "minor units" in checks["ledger.groups_linked"]["detail"]
    assert checks["fills.ledger_values_match"]["ok"] is False


def test_sub_minor_group_value_is_reported_not_absorbed(session: Session) -> None:
    """A row off the quantum cannot be summed, so it is named instead of rounded in."""
    session.add(
        LedgerEntryRow(
            id="sub-minor",
            group_id="sub-minor-group",
            account="cash:USD",
            asset="USD",
            amount=MINOR_UNIT / 10,
            usd_value=MINOR_UNIT / 10,
            kind="rounding",
        )
    )
    session.commit()

    report = reconciliation(session)
    check = _checks(report)["ledger.groups_balanced"]
    assert check["ok"] is False
    assert "sub-minor-group" in str(check["detail"])


def _strategy(session: Session, strategy_id: str) -> None:
    session.add(
        StrategyRow(
            id=strategy_id,
            name=strategy_id,
            chain=CHAIN,
            token_address=TOKEN,
            token_symbol="TEST",
            kind="momentum",
            params={"order_usd": 10, "interval_minutes": 60},
            status="active",
            created_by_kind="human",
            created_by_id="deployment",
            created_by_owner="deployment",
        )
    )


def test_a_strategy_order_names_the_run_row_that_decided_it(session: Session, settings) -> None:
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    _strategy(session, "strategy-linked")
    session.add(
        PaperOrderRow(
            id="strategy-order-linked",
            idempotency_key="strategy-linked-1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("10"),
            status="pending",
            strategy_id="strategy-linked",
        )
    )
    session.add(
        StrategyRunRow(
            id="run-linked",
            strategy_id="strategy-linked",
            action="buy",
            reason="MOMENTUM_ENTRY",
            inputs={},
            order_id="strategy-order-linked",
        )
    )
    session.commit()

    report = reconciliation(session)

    assert _checks(report)["strategy.runs_linked"]["ok"] is True


def test_an_order_no_run_row_names_is_reported(session: Session, settings) -> None:
    """A crash between the order and the run log leaves money with no reasoning."""
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    _strategy(session, "strategy-orphan-run")
    session.add(
        PaperOrderRow(
            id="strategy-order-orphaned",
            idempotency_key="strategy-orphan-1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("10"),
            status="pending",
            strategy_id="strategy-orphan-run",
        )
    )
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert checks["strategy.runs_linked"]["ok"] is False
    assert "strategy-order-orphaned" in checks["strategy.runs_linked"]["detail"]
    assert report["ok"] is False


def test_an_order_named_by_several_refusals_is_not_drift(session: Session, settings) -> None:
    """A refusal releases its window, so a retry logs its own row naming the same order."""
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    _strategy(session, "strategy-double-run")
    session.add(
        PaperOrderRow(
            id="strategy-order-double",
            idempotency_key="strategy-double-1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("10"),
            status="pending_approval",
            strategy_id="strategy-double-run",
        )
    )
    for index in (1, 2):
        session.add(
            StrategyRunRow(
                id=f"run-double-{index}",
                strategy_id="strategy-double-run",
                action="hold",
                reason="ORDER_REJECTED",
                inputs={},
                order_id="strategy-order-double",
            )
        )
    session.commit()

    report = reconciliation(session)

    assert _checks(report)["strategy.runs_linked"]["ok"] is True


def test_a_deleted_strategys_order_is_not_reported(session: Session, settings) -> None:
    """ADR-0022 removes the decision log with the strategy, so its orders are exempt."""
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    session.add(
        PaperOrderRow(
            id="strategy-order-deleted",
            idempotency_key="strategy-deleted-1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("10"),
            status="pending",
            strategy_id="strategy-gone",
        )
    )
    session.commit()

    report = reconciliation(session)

    assert _checks(report)["strategy.runs_linked"]["ok"] is True


SOLANA_CHAIN = "solana"
SOLANA_MINT = "So11111111111111111111111111111111111111112"


def _fill_for(session: Session, order: PaperOrderRow) -> PaperFillRow:
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    assert fill is not None
    return fill


def _assert_sell_reconciles(session: Session, order: PaperOrderRow) -> PaperFillRow:
    """A filled order records the executed notional, exactly, and the books reconcile."""
    assert order.status == "filled"
    fill = _fill_for(session, order)
    assert Decimal(order.amount_usd) == fill.notional_usd
    report = reconciliation(session)
    checks = _checks(report)
    assert checks["ledger.groups_linked"]["ok"] is True, checks["ledger.groups_linked"]
    assert report["ok"] is True, [check for check in report["checks"] if not check["ok"]]
    return fill


def test_partial_sell_records_the_executed_notional(
    session: Session, settings, dex, jupiter
) -> None:
    """#860: a venue sell proceeds at its own price, not the requested USD at the mark."""
    dex.set(make_snapshot(price=Decimal("2000"), chain=SOLANA_CHAIN, address=SOLANA_MINT))
    jupiter.price = Decimal("2000")
    place(
        session,
        settings,
        dex,
        jupiter,
        make_request(
            amount_usd="200", key="860-partial-buy", chain=SOLANA_CHAIN, token=SOLANA_MINT
        ),
    )
    # The venue now sells at 1999 while the mark still says 2000: $100 at the mark is
    # 0.05 tokens, and the route pays 0.05 * 1999, not the $100 that was asked for.
    jupiter.price = Decimal("1999")
    sell_request = make_request(
        side="sell",
        amount_usd="100",
        key="860-partial-sell",
        chain=SOLANA_CHAIN,
        token=SOLANA_MINT,
    )
    sell = place(session, settings, dex, jupiter, sell_request)

    fill = _assert_sell_reconciles(session, sell)
    assert fill.notional_usd == Decimal("99.95")
    # What was asked for is still on the row, in the policy evidence the gate enforced.
    assert sell.policy_json is not None
    assert Decimal(sell.policy_json["resolved_amount_usd"]) == Decimal("100")

    # The same key and payload still replay the same order after the fill recorded
    # the executed amount: the fingerprint was bound to the request at claim time.
    replay = place(session, settings, dex, jupiter, sell_request)
    assert replay.id == sell.id
    assert Decimal(replay.amount_usd) == fill.notional_usd


def test_sell_larger_than_the_position_clamps_and_reconciles(
    session: Session, settings, dex, jupiter
) -> None:
    """#860: the server clamps an oversell to what is held; the order records that sale."""
    dex.set(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    place(session, settings, dex, jupiter, make_request(amount_usd="100", key="860-clamp-buy"))
    sell = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(side="sell", amount_usd="500", key="860-clamp-sell"),
    )

    fill = _assert_sell_reconciles(session, sell)
    assert fill.quantity == Decimal("0.05")
    assert fill.notional_usd == Decimal("100")
    assert sell.policy_json is not None
    assert Decimal(sell.policy_json["resolved_amount_usd"]) == Decimal("500")


def test_full_exit_records_the_executed_notional(session: Session, settings, dex, jupiter) -> None:
    """#860: a server-sized full exit carries no USD request; its proceeds are the amount."""
    from ezchain_core import OrderRequest

    dex.set(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    place(session, settings, dex, jupiter, make_request(amount_usd="100", key="860-exit-buy"))
    dex.set(make_snapshot(price=Decimal("3000"), liquidity=Decimal("500000")))
    sell = place(
        session,
        settings,
        dex,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            amount_usd=Decimal("0"),
            idempotency_key="860-exit-sell",
            sell_percent=Decimal("100"),
        ),
    )

    fill = _assert_sell_reconciles(session, sell)
    assert fill.quantity == Decimal("0.05")
    assert fill.notional_usd == Decimal("150")


def test_sizes_that_round_record_the_executed_notional(
    session: Session, settings, dex, jupiter
) -> None:
    """#860: a quantity-sized sell's full-precision USD hint is not the journaled notional."""
    from ezchain_core import OrderRequest

    dex.set(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    place(session, settings, dex, jupiter, make_request(amount_usd="100", key="860-round-buy"))
    quantity = Decimal("0.011111111111111111")
    sell = place(
        session,
        settings,
        dex,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            # The caller's USD estimate at full precision (the protection-arm shape);
            # the journal books the proceeds quantized to the money quantum.
            amount_usd=quantity * Decimal("2000"),
            idempotency_key="860-round-sell",
            quantity=quantity,
            reduce_only=True,
        ),
    )

    fill = _assert_sell_reconciles(session, sell)
    assert fill.notional_usd == Decimal("22.22222222")
    assert sell.policy_json is not None
    assert Decimal(sell.policy_json["resolved_amount_usd"]) == quantity * Decimal("2000")


@pytest.mark.parametrize("amount_usd", ["1", "0.5", "33.33", "100"])
def test_partial_sells_at_rounding_sizes_reconcile(
    session: Session, settings, dex, jupiter, amount_usd: str
) -> None:
    """#860: every partial-sell size reconciles at a venue price off the mark."""
    dex.set(make_snapshot(price=Decimal("2000"), chain=SOLANA_CHAIN, address=SOLANA_MINT))
    jupiter.price = Decimal("2000")
    place(
        session,
        settings,
        dex,
        jupiter,
        make_request(
            amount_usd="200",
            key=f"860-round-{amount_usd}-buy",
            chain=SOLANA_CHAIN,
            token=SOLANA_MINT,
        ),
    )
    jupiter.price = Decimal("1999")
    sell = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(
            side="sell",
            amount_usd=amount_usd,
            key=f"860-round-{amount_usd}-sell",
            chain=SOLANA_CHAIN,
            token=SOLANA_MINT,
        ),
    )

    fill = _assert_sell_reconciles(session, sell)
    assert fill.notional_usd == (Decimal(amount_usd) / Decimal("2000") * Decimal("1999")).quantize(
        Decimal("0.00000001")
    )


def test_a_tampered_leg_fails_the_seal_check(session: Session, settings, dex, jupiter) -> None:
    """The read reports a tape that no longer matches its recorded head, and pages."""
    paper.ensure_genesis(session, settings.paper_starting_cash_usd)
    _buy(session, settings, dex, jupiter)

    session.execute(text("UPDATE ledger_entries SET usd_value = '0' WHERE seq = 1"))
    session.commit()

    report = reconciliation(session)

    checks = _checks(report)
    assert checks["ledger.seal"]["ok"] is False
    assert "ledger seal mismatch" not in checks["ledger.seal"]["detail"]
    assert "expected" in checks["ledger.seal"]["detail"]
    assert report["ok"] is False
