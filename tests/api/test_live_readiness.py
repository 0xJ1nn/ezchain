# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live readiness names each missing check, and the switch grants only when all pass.

The database is in-memory SQLite with the API's own schema, the quote is a row with a
fixed timestamp and the gate record is never signed. No key exists here and live mode is
never entered: the shipped check is the owner's gate and it is pinned as a refusal.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ezchain_api.models  # noqa: F401  (register tables on Base.metadata)
from ezchain_api.config import Settings, get_settings
from ezchain_api.db import Base
from ezchain_api.deps import get_session
from ezchain_api.mode import LiveGateRefused
from ezchain_api.models import MarketSnapshotRow, SystemFlagRow
from ezchain_api.routers import vault as router
from ezchain_api.services import api_keys, live_switch
from ezchain_api.services.live_switch import RISK_ACK_REQUIRED
from ezchain_api.services.system_flags import KILL_SWITCH_KEY
from ezchain_core import utcnow
from ezchain_core.reason_codes import (
    GATE_NOT_MET,
    KILL_SWITCH_ACTIVE,
    QUOTE_STALE,
    SIMULATION_FAILED,
)

OWNER = "user:alice"


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "build_hash": "9f2c0a1",
        "live_gate_record": None,
        "live_gate_key": "k" * 32,
        "live_enabled_chains": ["solana"],
        "chain_rpc_urls": {"solana": "http://127.0.0.1:8899"},
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture()
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as value:
        yield value


def snapshot(session: Session, *, age_seconds: int = 5) -> None:
    session.add(
        MarketSnapshotRow(
            chain="solana",
            token_address="Mint1111111111111111111111111111111111111111",
            symbol="TEST",
            name="Test token",
            source="test",
            observed_at=utcnow() - timedelta(seconds=age_seconds),
        )
    )
    session.commit()


def by_id(report: live_switch.LiveReadinessReport) -> dict[str, live_switch.ReadinessCheck]:
    return {check.id: check for check in report.checks}


def test_readiness_lists_every_check_in_a_fixed_order(session: Session) -> None:
    report = live_switch.live_readiness(session, settings())
    assert [check.id for check in report.checks] == [
        "quote_source",
        "transaction_simulation",
        "live_venue",
        "live_outbox",
        "vault_daemon",
        "reconciliation",
        "kill_switch",
        "live_gate",
        "live_executor_shipped",
    ]
    assert report.ready is False
    checks = by_id(report)
    assert checks["quote_source"].ok is False
    assert checks["quote_source"].reason_code == QUOTE_STALE
    assert checks["live_gate"].ok is False
    assert checks["live_gate"].reason_code == GATE_NOT_MET
    assert checks["live_executor_shipped"].ok is False
    assert "not shipped" in checks["live_executor_shipped"].detail


def test_a_fresh_quote_and_an_rpc_move_their_checks_to_ok(session: Session) -> None:
    snapshot(session)
    checks = by_id(live_switch.live_readiness(session, settings()))
    assert checks["quote_source"].ok is True
    assert checks["transaction_simulation"].ok is True


def test_a_stale_quote_and_a_missing_rpc_name_what_is_missing(session: Session) -> None:
    snapshot(session, age_seconds=600)
    checks = by_id(
        live_switch.live_readiness(
            session, settings(live_enabled_chains=["solana", "base"], chain_rpc_urls={})
        )
    )
    assert checks["quote_source"].ok is False
    assert "600s old" in checks["quote_source"].detail
    assert checks["transaction_simulation"].ok is False
    assert "base, solana" in checks["transaction_simulation"].detail
    assert checks["transaction_simulation"].reason_code == SIMULATION_FAILED


def test_an_armed_kill_switch_blocks_and_is_named(session: Session) -> None:
    session.add(SystemFlagRow(key=KILL_SWITCH_KEY, value={"active": True, "reason": "drill"}))
    session.commit()
    check = by_id(live_switch.live_readiness(session, settings()))["kill_switch"]
    assert check.ok is False
    assert check.reason_code == KILL_SWITCH_ACTIVE
    assert "armed" in check.detail


def test_the_report_carries_the_effective_limits_in_dollars(session: Session) -> None:
    report = live_switch.live_readiness(
        session,
        settings(
            live_max_order_minor=250_00000000,
            live_max_daily_notional_minor=1_000_00000000,
            live_max_daily_loss_minor=100_00000000,
        ),
    )
    assert report.limits["live_max_order_usd"] == "250"
    assert report.limits["live_max_daily_notional_usd"] == "1000"
    assert report.limits["live_max_daily_loss_usd"] == "100"
    assert report.limits["live_enabled_chains"] == ["solana"]


def test_an_unconfigured_cap_is_unset_not_zero(session: Session) -> None:
    """The executor reads a zero cap as not configured; the page must not show $0."""
    report = live_switch.live_readiness(session, settings())
    assert report.limits["live_max_order_usd"] is None
    assert report.limits["live_max_daily_notional_usd"] is None
    assert report.limits["live_max_daily_loss_usd"] is None


def all_pass_report() -> live_switch.LiveReadinessReport:
    checks = (
        live_switch.ReadinessCheck("quote_source", "Fresh quote source", True, "fresh"),
        live_switch.ReadinessCheck("transaction_simulation", "Transaction simulation", True, "ok"),
        live_switch.ReadinessCheck("reconciliation", "Reconciliation", True, "clean"),
        live_switch.ReadinessCheck("kill_switch", "Reachable kill switch", True, "released"),
        live_switch.ReadinessCheck("live_gate", "Signed live gate record", True, "verified"),
        live_switch.ReadinessCheck(
            "live_executor_shipped", "Live executor shipped", True, "shipped"
        ),
    )
    return live_switch.LiveReadinessReport(mode="paper", checks=checks, limits={})


def test_the_switch_refuses_without_the_risk_acknowledgement() -> None:
    service = live_switch.LiveSwitch(lambda: all_pass_report(), lambda _running, target: target)
    decision = service.request("live", acknowledge_risk=False)
    assert decision.granted is False
    assert decision.failed_check == "risk_acknowledged"
    assert decision.reason_code == RISK_ACK_REQUIRED


def test_the_switch_names_the_first_failed_check(session: Session) -> None:
    service = live_switch.LiveSwitch(
        lambda: live_switch.live_readiness(session, settings()),
        live_switch.no_runtime_switch,
    )
    decision = service.request("live", acknowledge_risk=True)
    assert decision.granted is False
    assert decision.failed_check == "quote_source"
    assert decision.mode == "paper"


def test_the_switch_grants_live_only_when_every_check_passes_and_applies_it() -> None:
    applied: list[str] = []

    def apply(_running: str, target: str) -> str:
        applied.append(target)
        return target

    service = live_switch.LiveSwitch(lambda: all_pass_report(), apply)
    decision = service.request("live", acknowledge_risk=True)
    assert decision.granted is True
    assert decision.switched is True
    assert decision.mode == "live"
    assert applied == ["live"]
    assert decision.to_dict()["ready"] is True


def test_the_switch_reports_the_server_readiness_verdict(session: Session) -> None:
    service = live_switch.LiveSwitch(
        lambda: live_switch.live_readiness(session, settings()),
        live_switch.no_runtime_switch,
    )
    decision = service.request("live", acknowledge_risk=True)
    assert decision.granted is False
    assert decision.to_dict()["ready"] is False


def test_returning_to_paper_is_always_granted() -> None:
    service = live_switch.LiveSwitch(lambda: all_pass_report(), lambda _running, target: target)
    decision = service.request("paper", acknowledge_risk=False)
    assert decision.granted is True
    assert decision.mode == "paper"


def test_the_shipped_applier_cannot_return_live() -> None:
    with pytest.raises(Exception) as raised:
        live_switch.no_runtime_switch("paper", "live")
    assert getattr(raised.value, "code", None) == GATE_NOT_MET
    assert live_switch.no_runtime_switch("paper", "paper") == "paper"


def test_a_live_process_is_never_told_it_returned_to_paper() -> None:
    """No runtime switch exists, so the answer names the kill switch and the restart."""
    report = replace(all_pass_report(), mode="live")
    service = live_switch.LiveSwitch(lambda: report, live_switch.no_runtime_switch)
    with pytest.raises(LiveGateRefused, match="still live; arm the kill switch"):
        service.request("paper", acknowledge_risk=False)


def client(session: Session, settings_value: Settings) -> TestClient:
    app = FastAPI()

    @app.middleware("http")
    async def _principal(request: Request, call_next: Any) -> Any:
        request.state.principal = api_keys.Principal(subject=OWNER, scopes=frozenset({"trade"}))
        return await call_next(request)

    app.include_router(router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings_value
    return TestClient(app)


def test_the_readiness_route_returns_every_check(session: Session) -> None:
    response = client(session, settings()).get("/api/v1/vault/live-readiness")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ready"] is False
    assert body["failed_check"] == "quote_source"
    assert [check["id"] for check in body["checks"]][-2:] == [
        "live_gate",
        "live_executor_shipped",
    ]


def test_the_switch_route_names_the_refusal(session: Session) -> None:
    http = client(session, settings())
    unacknowledged = http.post(
        "/api/v1/vault/live/switch", json={"target": "live", "acknowledge_risk": False}
    )
    assert unacknowledged.status_code == 200
    assert unacknowledged.json()["reason_code"] == RISK_ACK_REQUIRED

    read = http.post("/api/v1/vault/live/switch", json={"target": "live", "acknowledge_risk": True})
    assert read.status_code == 200
    body = read.json()
    assert body["granted"] is False
    assert body["ready"] is False
    assert body["failed_check"] == "quote_source"

    paper = http.post("/api/v1/vault/live/switch", json={"target": "paper"})
    assert paper.status_code == 200
    assert paper.json()["granted"] is True
    assert paper.json()["mode"] == "paper"
