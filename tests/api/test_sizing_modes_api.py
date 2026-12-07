# SPDX-License-Identifier: AGPL-3.0-or-later
"""The order API sizes by USD, equity percent or risk to the stop (#700)."""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_paper_orders import CHAIN, TOKEN, FakeDex, _paper_client

from ezchain_api.models import PaperFillRow, PaperOrderRow, ProtectionArmRow


def _buy(client: TestClient, key: str, **sizing: object) -> dict:
    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "idempotency_key": key,
            **sizing,
        },
    )
    assert response.status_code in (201, 422), response.text
    return response.json() if response.status_code == 201 else response.json()


def _notional(session: Session, order_id: str) -> Decimal:
    row = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order_id))
    assert row is not None
    return row.notional_usd


def test_fixed_usd_fills_the_named_notional(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    body = _buy(client, "size-usd-1", amount_usd="25")
    assert body["status"] == "filled"
    assert _notional(session, body["id"]) == Decimal("25")


def test_equity_percent_is_computed_from_the_account(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    # Starting paper equity is 10,000; the mid profile allows at most $100 per order.
    body = _buy(client, "size-equity-1", equity_pct="1", risk_profile="mid")
    assert body["status"] == "filled", body
    assert _notional(session, body["id"]) == Decimal("100")


def test_risk_to_stop_sets_the_notional_and_arms_the_stop(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    # $5 of risk over a 5% stop is $100 of notional, and the stop becomes an arm.
    body = _buy(client, "size-risk-1", risk_usd="5", stop_loss_pct="5", risk_profile="mid")
    assert body["status"] == "filled", body
    assert _notional(session, body["id"]) == Decimal("100")
    arm = session.scalar(select(ProtectionArmRow))
    assert arm is not None
    assert arm.params == {"loss_pct": "5"}
    assert arm.order_id == body["id"]


def test_risk_without_a_stop_is_422(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "idempotency_key": "size-risk-nostop",
            "risk_usd": "5",
        },
    )
    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_two_sizing_inputs_are_422(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "idempotency_key": "size-two-modes",
            "amount_usd": "25",
            "equity_pct": "1",
        },
    )
    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_equity_percent_on_a_sell_is_422(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "sell",
            "idempotency_key": "size-sell-pct",
            "amount_usd": "10",
            "equity_pct": "1",
        },
    )
    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None
