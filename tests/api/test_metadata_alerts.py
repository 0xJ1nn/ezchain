# SPDX-License-Identifier: AGPL-3.0-or-later
"""Metadata alert rules, window boundaries and the fail-closed outage path.

The observations are recorded-shaped fixtures with a fixed clock. No provider is called.
An alert only moves money by arming the protection path, which owns the reduce-only sell.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from ezchain_adapters.errors import UpstreamError
from ezchain_adapters.metadata import TokenMetadataObservation
from ezchain_api.actor import ACTOR_HUMAN, OrderActor
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_session
from ezchain_api.models import LedgerEntryRow, ProtectionArmRow
from ezchain_api.routers import metadata
from ezchain_api.services import agent_permissions
from ezchain_api.services.alerts import (
    AlertRuleError,
    MetadataAlertEventRow,
    MetadataAlertRunner,
    MetadataAlertSampleRow,
    add_rule,
    evaluate_rule,
    list_rules,
)
from ezchain_api.services.alerts.evaluate import change_pct, decide
from ezchain_core import SourceRef
from ezchain_core.ledger import position_account

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
CHAIN = "solana"
TOKEN = "Token1111111111111111111111111111111111111"
OWNER = "person-1"


class PrincipalInjector(BaseHTTPMiddleware):
    """Resolve a principal from a header, as the auth middleware would."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Any:
        subject = request.headers.get("x-principal")
        agent = request.headers.get("x-agent-key")
        if subject:
            request.state.principal = SimpleNamespace(
                subject=subject, key_id=agent, legacy=agent is None
            )
        return await call_next(request)


def _scoped_client(router: Any, session: Session, settings: Any) -> TestClient:
    """A client whose principal comes from the request header, never from a body field."""
    app = FastAPI()
    app.add_middleware(PrincipalInjector)
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


@pytest.fixture
def session_factory(engine: Any) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


class FakeFetcher:
    def __init__(self, *observations: TokenMetadataObservation | Exception) -> None:
        self._observations = list(observations)
        self.calls = 0

    async def fetch(self, chain: str, address: str) -> TokenMetadataObservation:
        self.calls += 1
        if not self._observations:
            raise AssertionError("the loop fetched more observations than the fixture allows")
        item = self._observations.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _observation(
    *,
    liquidity: Decimal | None,
    holders: int | None = 1000,
    dev_holdings: Decimal | None = Decimal("1"),
    price: Decimal = Decimal("1"),
    seen: datetime | None = None,
) -> TokenMetadataObservation:
    source = SourceRef("dexscreener", "https://dexscreener.com", seen or NOW)
    return TokenMetadataObservation(
        chain=CHAIN,
        address=TOKEN,
        source=source,
        symbol="TOKEN",
        price_usd=price,
        liquidity_usd=liquidity,
        holders=holders,
        dev_holdings_pct=dev_holdings,
        pair_created_at=NOW - timedelta(days=2),
    )


def _runner(
    session_factory: Any, *observations: TokenMetadataObservation | Exception
) -> MetadataAlertRunner:
    return MetadataAlertRunner(
        session_factory,
        FakeFetcher(*observations),
        interval_seconds=1,
        ttl_seconds=1e-9,
    )


async def _passes(runner: MetadataAlertRunner, count: int) -> list[int]:
    return [await runner.run_once(now=NOW) for _ in range(count)]


def _rule(session: Session, field: str, **values: Any):
    return add_rule(
        session,
        owner=values.get("owner", OWNER),
        chain=CHAIN,
        token_address=TOKEN,
        field=field,
        direction=values.get("direction", "down"),
        threshold_pct=values.get("threshold_pct", Decimal(20)),
        window=values.get("window", "5m"),
        action=values.get("action", "notify"),
        now=NOW,
    )


def test_decide_boundaries() -> None:
    assert change_pct(Decimal(100), Decimal(80)) == Decimal(-20)
    assert decide(Decimal(100), Decimal(80), direction="down", threshold_pct=Decimal(20))
    assert not decide(Decimal(100), Decimal("80.01"), direction="down", threshold_pct=Decimal(20))
    assert decide(Decimal(100), Decimal(120), direction="up", threshold_pct=Decimal(20))
    assert change_pct(Decimal(0), Decimal(1)) is None


def test_rule_validation_and_idempotency(session: Session) -> None:
    first = _rule(session, "market.liquidity_usd")
    repeat = _rule(session, "market.liquidity_usd")
    assert repeat.id == first.id
    # A different threshold is a different rule, never the looser one handed back.
    tighter = _rule(session, "market.liquidity_usd", threshold_pct=Decimal(10))
    assert tighter.id != first.id
    assert tighter.threshold_pct == Decimal(10)
    assert {
        row["id"] for row in list_rules(session, owner=OWNER, chain=CHAIN, token_address=TOKEN)
    } == {first.id, tighter.id}
    for field, kwargs in (
        ("market.unknown", {}),
        ("market.liquidity_usd", {"window": "7d"}),
        ("market.liquidity_usd", {"direction": "sideways"}),
        ("market.liquidity_usd", {"action": "trade"}),
        ("market.liquidity_usd", {"threshold_pct": Decimal(0)}),
    ):
        with pytest.raises(AlertRuleError):
            _rule(session, field, **kwargs)
    assert len(list_rules(session, owner=OWNER, chain=CHAIN, token_address=TOKEN)) == 2


def test_router_creates_and_lists_rules(
    client_for: Any, session: Session, settings: Settings
) -> None:
    client: TestClient = _scoped_client(metadata.router, session, settings)
    person = {"x-principal": OWNER}
    payload = {
        "field": "holders.count",
        "direction": "down",
        "threshold_pct": "10",
        "window": "1h",
        "action": "notify",
    }
    created = client.post(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json=payload, headers=person)
    assert created.status_code == 200
    assert created.json()["field"] == "holders.count"
    listed = client.get(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", headers=person)
    assert [row["id"] for row in listed.json()] == [created.json()["id"]]
    bad = client.post(
        f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json={**payload, "window": "7d"}, headers=person
    )
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "METADATA_ALERT_INVALID_RULE"
    removed = client.delete(
        f"/api/tokens/{CHAIN}/{TOKEN}/alerts/{created.json()['id']}", headers=person
    )
    assert removed.json() == {"removed": True}
    assert client.get(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", headers=person).json() == []


def test_a_rule_belongs_to_the_caller_who_wrote_it(
    client_for: Any, session: Session, settings: Settings
) -> None:
    """One principal's rule is never listed, deleted or reported to another."""
    client = _scoped_client(metadata.router, session, settings)
    mine = {"x-principal": "person-1"}
    theirs = {"x-principal": "person-2"}
    payload = {
        "field": "market.liquidity_usd",
        "direction": "down",
        "threshold_pct": "20",
        "window": "5m",
        "action": "exit",
    }
    created = client.post(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json=payload, headers=mine)
    assert created.status_code == 200
    rule_id = created.json()["id"]

    assert client.get(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", headers=theirs).json() == []
    assert client.delete(
        f"/api/tokens/{CHAIN}/{TOKEN}/alerts/{rule_id}", headers=theirs
    ).json() == {"removed": False}
    # The owner's rule survived the other principal's delete and is still listed to them.
    assert [
        row["id"] for row in client.get(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", headers=mine).json()
    ] == [rule_id]


def test_a_read_only_agent_key_may_not_write_a_rule(
    client_for: Any, session: Session, settings: Settings
) -> None:
    """An armed exit outlives the app, so a read-only agent is refused the write."""
    client = _scoped_client(metadata.router, session, settings)
    person = {"x-principal": OWNER}
    agent = {"x-principal": OWNER, "x-agent-key": "key-1"}
    payload = {
        "field": "market.liquidity_usd",
        "direction": "down",
        "threshold_pct": "20",
        "window": "5m",
        "action": "exit",
    }
    created = client.post(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json=payload, headers=person)
    assert created.status_code == 200
    rule_id = created.json()["id"]

    agent_permissions.set_mode(
        session,
        user=OWNER,
        mode="read_only",
        actor=OrderActor(ACTOR_HUMAN, OWNER),
        settings=settings,
    )
    refused = client.post(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json=payload, headers=agent)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "PERMISSION_READ_ONLY"
    removed = client.delete(f"/api/tokens/{CHAIN}/{TOKEN}/alerts/{rule_id}", headers=agent)
    assert removed.status_code == 409
    # The agent may still read the owner's rules, and the refused delete changed nothing.
    assert [
        row["id"] for row in client.get(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", headers=agent).json()
    ] == [rule_id]

    rows = session.scalars(select(metadata.alerts.MetadataAlertRuleRow)).all()
    assert len(rows) == 1 and rows[0].owner == OWNER


def test_only_a_person_may_arm_an_exit_rule(
    client_for: Any, session: Session, settings: Settings
) -> None:
    """An agent in ``auto`` still may not arm an exit, but may create a notify rule.

    The mode gate alone would allow the write: ``auto`` releases a configure. The rule a
    person needs is narrower than the mode, because an exit rule sells a position the
    person owns. This pins the refusal, the sibling write it must not swallow, and the
    person's own arm of the same rule, so deleting the branch fails here.
    """
    client = _scoped_client(metadata.router, session, settings)
    person = {"x-principal": OWNER}
    agent = {"x-principal": OWNER, "x-agent-key": "key-1"}
    agent_permissions.set_mode(
        session,
        user=OWNER,
        mode="auto",
        actor=OrderActor(ACTOR_HUMAN, OWNER),
        settings=settings,
    )
    payload = {
        "field": "market.liquidity_usd",
        "direction": "down",
        "threshold_pct": "20",
        "window": "5m",
        "action": "exit",
    }
    refused = client.post(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json=payload, headers=agent)
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "METADATA_ALERT_AGENT_WRITE_REFUSED"
    assert client.get(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", headers=agent).json() == []

    # The same key in the same mode may still create a rule that only notifies.
    notify = client.post(
        f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json={**payload, "action": "notify"}, headers=agent
    )
    assert notify.status_code == 200

    # A person arming the same exit is allowed: the refusal is about who, not the rule.
    armed = client.post(f"/api/tokens/{CHAIN}/{TOKEN}/alerts", json=payload, headers=person)
    assert armed.status_code == 200
    assert armed.json()["action"] == "exit"


def test_the_fired_log_is_scoped_to_the_rule_owner(
    client_for: Any, session: Session, settings: Settings
) -> None:
    """A fired alert is reported to the rule's owner only, even on the same token."""
    mine = _rule(session, "market.liquidity_usd", owner=OWNER)
    theirs = _rule(session, "market.liquidity_usd", owner="person-2")
    for rule in (mine, theirs):
        session.add(
            MetadataAlertEventRow(
                rule_id=rule.id,
                chain=CHAIN,
                token_address=TOKEN,
                field=rule.field,
                code="METADATA_ALERT_TRIGGERED",
                detail=f"fired for {rule.owner}",
                triggered_at=NOW,
            )
        )
    session.commit()
    client = _scoped_client(metadata.router, session, settings)

    owner_view = client.get(
        f"/api/tokens/{CHAIN}/{TOKEN}/alerts/fired", headers={"x-principal": OWNER}
    )
    assert [row["detail"] for row in owner_view.json()] == [f"fired for {OWNER}"]
    other_view = client.get(
        f"/api/tokens/{CHAIN}/{TOKEN}/alerts/fired", headers={"x-principal": "person-2"}
    )
    assert [row["detail"] for row in other_view.json()] == ["fired for person-2"]


def test_the_same_terms_by_two_owners_are_two_rules(session: Session) -> None:
    """Identity is per owner: one principal's create is never answered with another's rule."""
    first = _rule(session, "market.liquidity_usd")
    second = _rule(session, "market.liquidity_usd", owner="person-2")
    assert first.id != second.id
    assert [
        row["id"] for row in list_rules(session, owner=OWNER, chain=CHAIN, token_address=TOKEN)
    ] == [first.id]
    assert [
        row["id"] for row in list_rules(session, owner="person-2", chain=CHAIN, token_address=TOKEN)
    ] == [second.id]


@pytest.mark.asyncio
async def test_liquidity_drop_fires_after_two_samples(
    session_factory: Any, session: Session
) -> None:
    _rule(session, "market.liquidity_usd", threshold_pct=Decimal(20))
    runner = _runner(
        session_factory,
        _observation(liquidity=Decimal(1000), seen=NOW - timedelta(minutes=4)),
        _observation(liquidity=Decimal(800)),
    )
    assert await _passes(runner, 2) == [0, 1]
    events = session.scalars(select(MetadataAlertEventRow)).all()
    assert len(events) == 1
    assert events[0].code == "METADATA_ALERT_TRIGGERED"
    assert events[0].arm_id is None
    assert "liquidity_usd moved from 1000 to 800" in events[0].detail


@pytest.mark.asyncio
async def test_smaller_drop_and_unknown_value_do_not_fire(
    session_factory: Any, session: Session
) -> None:
    _rule(session, "market.liquidity_usd", threshold_pct=Decimal(20))
    runner = _runner(
        session_factory,
        _observation(liquidity=Decimal(1000), seen=NOW - timedelta(minutes=4)),
        _observation(liquidity=Decimal(850)),
    )
    assert await _passes(runner, 2) == [0, 0]
    assert session.scalars(select(MetadataAlertEventRow)).all() == []

    holders_rule = _rule(session, "holders.count", window="1h")
    empty = _runner(
        session_factory,
        _observation(liquidity=None, holders=None, seen=NOW - timedelta(minutes=4)),
        _observation(liquidity=None, holders=None),
    )
    assert await _passes(empty, 2) == [0, 0]
    assert (
        session.scalars(
            select(MetadataAlertSampleRow).where(MetadataAlertSampleRow.rule_id == holders_rule.id)
        ).all()
        == []
    )


@pytest.mark.asyncio
async def test_source_outage_never_fires(session_factory: Any, session: Session) -> None:
    _rule(session, "market.liquidity_usd")
    runner = _runner(
        session_factory,
        UpstreamError("offline"),
        _observation(liquidity=Decimal(800)),
    )
    assert await _passes(runner, 2) == [0, 0]
    assert session.scalars(select(MetadataAlertEventRow)).all() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "before", "after"),
    (
        ("holders.count", 1000, 890),
        ("holders.dev_holdings_pct", Decimal("10"), Decimal("8")),
    ),
)
async def test_holders_and_dev_selling_rules_fire(
    session_factory: Any, session: Session, field: str, before: Any, after: Any
) -> None:
    _rule(session, field, threshold_pct=Decimal(10), window="1h")
    kwargs = "holders" if field == "holders.count" else "dev_holdings"
    runner = _runner(
        session_factory,
        _observation(liquidity=Decimal(1), **{kwargs: before}, seen=NOW - timedelta(minutes=30)),
        _observation(liquidity=Decimal(1), **{kwargs: after}),
    )
    assert await _passes(runner, 2) == [0, 1]


@pytest.mark.asyncio
async def test_exit_rule_arms_the_protection_path(session_factory: Any, session: Session) -> None:
    session.add(
        LedgerEntryRow(
            group_id="g1",
            account=position_account(CHAIN, TOKEN),
            asset=TOKEN,
            amount=Decimal(100),
            usd_value=Decimal(1000),
            kind="buy",
        )
    )
    session.commit()
    _rule(session, "market.liquidity_usd", action="exit")
    runner = _runner(
        session_factory,
        _observation(liquidity=Decimal(1000), seen=NOW - timedelta(minutes=4)),
        _observation(liquidity=Decimal(800), price=Decimal("0.01")),
        _observation(liquidity=Decimal(800), price=Decimal("0.01")),
    )
    assert await _passes(runner, 3) == [0, 1, 0]
    event = session.scalar(select(MetadataAlertEventRow))
    assert event is not None and event.arm_id is not None
    arm = session.get(ProtectionArmRow, event.arm_id)
    assert arm is not None
    assert arm.kind == "stop_loss"
    assert arm.status == "armed"
    assert arm.params["sell_fraction"] == 1 or arm.params["sell_fraction"] == "1"


@pytest.mark.asyncio
async def test_an_alert_never_arms_an_exit_on_the_live_account(
    session_factory: Any, session: Session, client_for: Any, settings: Settings
) -> None:
    for book in ("paper", "live"):
        session.add(
            LedgerEntryRow(
                group_id=f"g-{book}",
                book=book,
                account=position_account(CHAIN, TOKEN),
                asset=TOKEN,
                amount=Decimal(100),
                usd_value=Decimal(1000),
                kind="buy",
            )
        )
    session.commit()
    # Written while the account was paper; it must not start selling real money.
    _rule(session, "market.liquidity_usd", action="exit")
    runner = MetadataAlertRunner(
        session_factory,
        FakeFetcher(
            _observation(liquidity=Decimal(1000), seen=NOW - timedelta(minutes=4)),
            _observation(liquidity=Decimal(800), price=Decimal("0.01")),
        ),
        ttl_seconds=1e-9,
        mode="live",
    )
    assert await _passes(runner, 2) == [0, 1]
    event = session.scalar(select(MetadataAlertEventRow))
    assert event is not None and event.arm_id is None
    assert "No exit was armed" in event.detail
    assert session.scalar(select(ProtectionArmRow)) is None

    live = client_for(
        metadata.router,
        {get_settings: lambda: settings.model_copy(update={"execution_mode": "live"})},
    )
    refused = live.post(
        f"/api/tokens/{CHAIN}/{TOKEN}/alerts",
        json={
            "field": "market.liquidity_usd",
            "direction": "down",
            "threshold_pct": "25",
            "window": "5m",
            "action": "exit",
        },
    )
    assert refused.status_code == 422
    assert "live account" in refused.json()["detail"]["message"]


@pytest.mark.asyncio
async def test_stale_observation_never_becomes_a_sample(
    session_factory: Any, session: Session
) -> None:
    _rule(session, "market.liquidity_usd")
    runner = _runner(
        session_factory,
        _observation(liquidity=Decimal(1000), seen=NOW - timedelta(minutes=10)),
        _observation(liquidity=Decimal(800), seen=NOW - timedelta(minutes=10)),
    )
    assert await _passes(runner, 2) == [0, 0]
    assert session.scalars(select(MetadataAlertSampleRow)).all() == []


def test_evaluate_rule_is_pure_chain_of_two_samples(session: Session) -> None:
    rule = _rule(session, "market.liquidity_usd")
    from ezchain_api.services.metadata.build import build_response

    first = build_response(_observation(liquidity=Decimal(1000), seen=NOW - timedelta(minutes=4)))
    assert evaluate_rule(session, rule, first, now=NOW) is None
    second = build_response(_observation(liquidity=Decimal(800)))
    event = evaluate_rule(session, rule, second, now=NOW)
    assert event is not None and event["code"] == "METADATA_ALERT_TRIGGERED"
