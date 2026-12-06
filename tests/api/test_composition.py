# SPDX-License-Identifier: AGPL-3.0-or-later
"""The composition root owns the order executor; a missing one fails loudly.

The routes used to carry a ``MissingOrderExecutor`` fallback and a 503 with a made-up
``ORDER_EXECUTOR_UNAVAILABLE`` reason, which made a wiring bug look like a normal refusal.
The seam is gone: the startup check refuses a root that forgot the executor, and the route
resolves only what was wired.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from ezchain_api import composition
from ezchain_api.config import get_settings
from ezchain_api.deps import get_session
from ezchain_api.models import LedgerEntryRow, ProtectionArmRow
from ezchain_api.routers import protection
from ezchain_api.routers.strategies import _order_executor
from ezchain_api.services import strategies as strategy_service

CHAIN = "solana"
TOKEN = "So11111111111111111111111111111111111111112"


class FakeExecutor:
    def __init__(self) -> None:
        self.requests: list[object] = []

    async def place_order(self, request: object) -> str:
        self.requests.append(request)
        return "order-test-1"


def test_the_composition_check_passes_when_the_executor_is_wired() -> None:
    app = FastAPI()
    executor = FakeExecutor()
    app.state.order_executor = executor

    composition.verify_composition(app)

    typed = SimpleNamespace(app=app)
    assert composition.require_order_executor(typed) is executor
    assert _order_executor(typed) is executor


def test_the_composition_check_names_the_missing_collaborator() -> None:
    with pytest.raises(RuntimeError, match="app.state.order_executor"):
        composition.verify_composition(FastAPI())

    with pytest.raises(RuntimeError, match="app.state.order_executor"):
        composition.require_order_executor(SimpleNamespace(app=FastAPI()))


def test_the_stub_is_gone_from_the_service_module() -> None:
    assert not hasattr(strategy_service, "MissingOrderExecutor")


def _arm(session: Session) -> ProtectionArmRow:
    from ezchain_core.ledger import position_account

    session.add(
        LedgerEntryRow(
            group_id="g1",
            account=position_account(CHAIN, TOKEN),
            asset=TOKEN,
            amount=Decimal("100"),
            usd_value=Decimal("100"),
            kind="buy",
        )
    )
    session.commit()
    return protection.protection_service.create_arm(
        session,
        chain=CHAIN,
        token_address=TOKEN,
        token_symbol="TEST",
        kind="stop_loss",
        params={"price_usd": "90"},
    )


def test_an_unwired_arm_evaluation_is_a_server_error_not_a_fake_503(
    session: Session, settings
) -> None:
    arm = _arm(session)
    app = FastAPI()
    app.include_router(protection.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post(f"/api/v1/protection/arms/{arm.id}/evaluate")

    assert response.status_code == 500, response.text
    assert "ORDER_EXECUTOR_UNAVAILABLE" not in response.text
