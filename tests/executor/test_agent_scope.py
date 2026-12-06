# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agent and strategy orders are refused outside the user's session-key scope.

A person's order still goes to their own wallet. An unattended order is checked against the
scope before a venue sees it, with a fake signer and test-vector handles only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from ezchain_core import (
    AUTOMATION_FULL,
    CUSTODY_LOCAL_VAULT,
    DISCLOSURE_AUTOMATION_OPT_IN,
    ApprovedIntent,
    AutomationSetting,
    Intent,
    RiskDisclosure,
    VaultRefused,
)
from ezchain_core.vault import KeyHandle, SessionKey, SessionScope
from ezchain_executor import (
    ExecutionPipeline,
    FakeVenue,
    KillSwitch,
    MemoryJournal,
    MemorySessionKeyStore,
    SessionKeyVault,
    SessionScopeGuard,
    SignerSignature,
)

from .test_pipeline import buy, limits, make_snapshot

OWNER = "user-1"
HANDLE = "handle-0001"
CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
# The pipeline reads its own clock, so the key these tests mint must be alive when the test
# runs, not on a date chosen at authoring time. A fixed expiry made the pipeline test fail on
# the day the calendar passed it, with an expiry refusal standing in for a scope refusal.
NOW = datetime.now(UTC).replace(microsecond=0)
FINGERPRINT = "a" * 64


@dataclass(frozen=True)
class FakeHandleResolver:
    handle_id: str | None

    def for_intent(self, intent: Intent) -> str | None:
        return self.handle_id


def signer(secret: bytes, payload: bytes) -> SignerSignature:
    return SignerSignature(signature=b"TEST_ONLY_signature-0001", fingerprint=FINGERPRINT)


def scope(**overrides: object) -> SessionScope:
    values: dict[str, object] = {
        "owner": OWNER,
        "chain": CHAIN,
        "token_allowlist": (TOKEN,),
        "max_per_trade_usd": Decimal("100"),
        "max_per_day_usd": Decimal("200"),
        "expires_at": NOW + timedelta(hours=1),
    }
    values.update(overrides)
    return SessionScope(**values)  # type: ignore[arg-type]


def guard(
    *,
    handle_id: str | None = HANDLE,
    allowed_token: str = TOKEN,
    max_per_trade: str = "100",
) -> SessionScopeGuard:
    handle = KeyHandle(
        handle_id=HANDLE,
        owner=OWNER,
        custody=CUSTODY_LOCAL_VAULT,
        chain=CHAIN,
        address="Wallet11111111111111111111111111111111111111",
        fingerprint=FINGERPRINT,
    )
    public = MemorySessionKeyStore()
    public.put(
        SessionKey(
            handle=handle,
            scope=scope(
                token_allowlist=(allowed_token,),
                max_per_trade_usd=Decimal(max_per_trade),
                max_per_day_usd=Decimal("200"),
            ),
        )
    )
    vault = SessionKeyVault(store=public, transport=FakeTransport())
    return SessionScopeGuard(
        vault=vault,
        handles=FakeHandleResolver(handle_id),
        cluster="testnet",
        recipient="Wallet11111111111111111111111111111111111111",
        program_id=PROGRAM,
    )


class FakeTransport:
    """A test transport: no key, no device, just a recorded call."""

    def __init__(self) -> None:
        self.calls = 0

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        self.calls += 1
        return signer(b"TEST_ONLY_KEY_vector-0001", payload)


def approved(mint: str = TOKEN) -> ApprovedIntent:
    return ApprovedIntent(
        chain=CHAIN,
        cluster="testnet",
        mint=mint,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("49"),
        recipient="Wallet11111111111111111111111111111111111111",
        program_id=PROGRAM,
        idempotency_key="agent-scope-0001",
        actor=OWNER,
    )


def order() -> object:
    from ezchain_core import Quote, RiskDecision, SourceRef, utcnow
    from ezchain_core.execution import Order

    quote = Quote(
        chain=CHAIN,
        token_in="USD",
        token_out=TOKEN,
        side="buy",
        amount_in=Decimal("100"),
        amount_out=Decimal("50"),
        price=Decimal("2"),
        price_impact_pct=Decimal("0"),
        fee_usd=Decimal("0"),
        kind="test_mark",
        route="test",
        source=SourceRef("test", None, utcnow()),
    )
    return Order(
        id="order-1",
        idempotency_key="agent-scope-0001",
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        amount_usd=Decimal("100"),
        quantity=Decimal("50"),
        quote=quote,
        risk_decision=RiskDecision(allowed=True, reasons=()),
        actor=OWNER,
    )


@pytest.mark.parametrize(
    ("automation", "strategy", "required"),
    [
        (None, None, False),
        ("rule-1", None, True),
        (None, "strategy-1", True),
    ],
)
def test_only_unattended_orders_need_a_session_key(
    automation: str | None, strategy: str | None, required: bool
) -> None:
    intent = buy(automation=automation, strategy_id=strategy)
    assert SessionScopeGuard.requires_scope(intent) is required


def test_an_in_scope_agent_order_authorizes() -> None:
    result = guard().check(buy(automation="rule-1"), order(), notional_usd=Decimal("100"), now=NOW)  # type: ignore[arg-type]
    assert result is not None
    assert result.handle.owner == OWNER


def test_an_out_of_scope_agent_order_refuses() -> None:
    with pytest.raises(VaultRefused):
        guard(allowed_token="AnotherMint11111111111111111111111111111111").check(
            buy(automation="rule-1"),
            order(),
            notional_usd=Decimal("100"),
            now=NOW,  # type: ignore[arg-type]
        )


def test_a_cap_breach_refuses_even_inside_the_token_allow_list() -> None:
    with pytest.raises(VaultRefused):
        guard(max_per_trade="50").check(
            buy(automation="rule-1"),
            order(),
            notional_usd=Decimal("100"),
            now=NOW,  # type: ignore[arg-type]
        )


def test_the_daily_cap_binds_after_two_hundred_dollars() -> None:
    # The guard reserves the spend as it authorizes, so the day runs out as orders run.
    scoped = guard()  # max_per_trade 100, max_per_day 200
    allowed: list[object] = []
    refused: list[str] = []
    for _ in range(4):
        try:
            allowed.append(
                scoped.check(
                    buy(automation="rule-1"),
                    order(),
                    notional_usd=Decimal("100"),
                    now=NOW,  # type: ignore[arg-type]
                )
            )
        except VaultRefused as exc:
            refused.append(exc.code)
    assert len(allowed) == 2
    assert refused == ["VAULT_APPROVAL_DENIED", "VAULT_APPROVAL_DENIED"]
    stored = scoped.vault.store.get(HANDLE, OWNER)
    assert stored is not None and stored.scope.spent_today_usd == Decimal("200")


def test_a_missing_handle_refuses_before_a_signature() -> None:
    with pytest.raises(VaultRefused) as raised:
        guard(handle_id=None).check(
            buy(automation="rule-1"),
            order(),
            notional_usd=Decimal("100"),
            now=NOW,  # type: ignore[arg-type]
        )
    assert raised.value.code == "VAULT_UNKNOWN_HANDLE"


def test_a_person_order_needs_no_session_key() -> None:
    assert (
        guard(handle_id=None).check(
            buy(),
            order(),
            notional_usd=Decimal("100"),
            now=NOW,  # type: ignore[arg-type]
        )
        is None
    )


def automation_setting() -> AutomationSetting:
    return AutomationSetting(
        user=OWNER,
        tier=AUTOMATION_FULL,
        disclosure=RiskDisclosure(
            point=DISCLOSURE_AUTOMATION_OPT_IN,
            user=OWNER,
            acknowledged_at=NOW,
            version="test-1",
        ),
    )


@pytest.mark.asyncio
async def test_the_pipeline_refuses_an_out_of_scope_agent_order_before_submit() -> None:
    venue = FakeVenue()
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
        automation_settings=lambda actor: automation_setting(),
        session_scope=guard(allowed_token="AnotherMint11111111111111111111111111111111"),
    )
    result = await pipe.run(
        buy(actor=OWNER, automation="rule-1", idempotency_key="agent-scope-pipeline"),
        snapshot=make_snapshot(),
    )
    assert result.status == "rejected"
    assert result.reason == "VAULT_APPROVAL_DENIED"
    assert venue.submit_calls == 0
    assert len(journal) == 0


@pytest.mark.asyncio
async def test_a_person_order_still_runs_with_the_guard_configured() -> None:
    venue = FakeVenue()
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
        session_scope=guard(handle_id=None),
    )
    result = await pipe.run(
        buy(actor=OWNER, idempotency_key="agent-scope-human"), snapshot=make_snapshot()
    )
    assert result.status == "filled"
    assert venue.submit_calls == 1


@pytest.mark.asyncio
async def test_the_pipeline_refuses_the_third_order_past_the_daily_cap() -> None:
    # An agent's day is spent by the orders the guard authorized, not by signatures: the
    # pipeline signs through its own boundary, so only ``reserve`` can decrement the budget.
    venue = FakeVenue()
    journal = MemoryJournal()
    scoped = guard()  # max_per_trade 100, max_per_day 200
    pipe = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
        automation_settings=lambda actor: automation_setting(),
        session_scope=scoped,
    )
    results = [
        await pipe.run(
            buy(actor=OWNER, automation="rule-1", idempotency_key=f"agent-scope-daily-{n}"),
            snapshot=make_snapshot(),
        )
        for n in range(3)
    ]
    assert [result.status for result in results[:2]] == ["filled", "filled"]
    assert results[2].status == "rejected"
    assert results[2].reason == "VAULT_APPROVAL_DENIED"
    assert venue.submit_calls == 2
    stored = scoped.vault.store.get(HANDLE, OWNER)
    assert stored is not None and stored.scope.spent_today_usd == Decimal("200")
