# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live mode is gated before the one pipeline, and every result says which book it is.

The gate verifier is injected by the caller that owns the build; no record, signature or key
is read here. A fake pipeline stands in for the reference pipeline so the refusal can be
proved to happen before any order stage runs.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from ezchain_core import ExecutionResult, Fill, Intent, Order, Quote, RiskDecision, SourceRef
from ezchain_core.reason_codes import GATE_NOT_MET
from ezchain_executor import LiveExecutionPipeline, LiveGateRefused, ModeTaggedResult
from ezchain_executor.outbox import Reconciliation

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


@dataclass(frozen=True)
class FakeGateRecord:
    """Test-only gate record. The value is a constant, never a key or a signature."""

    build_hash: str = "TEST_ONLY_BUILD_HASH"
    checklist_version: str = "1.0.0"
    approver: str = "TEST_ONLY_APPROVER"
    approved_at: datetime = datetime(2026, 1, 1, tzinfo=UTC)
    fingerprint: str = "TEST_ONLY_BUILD_FINGERPRINT"


def verified_record() -> FakeGateRecord:
    return FakeGateRecord()


def intent() -> Intent:
    return Intent(
        side="buy",
        amount_usd=Decimal("10"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="live-pipeline-test-0001",
    )


def result() -> ExecutionResult:
    return ExecutionResult(
        intent=intent(),
        status="rejected",
        risk_decision=RiskDecision(allowed=False, reasons=()),
        reason="TEST_ONLY_REFUSAL",
    )


def filled_result() -> ExecutionResult:
    value = intent()
    observed_at = datetime(2026, 1, 1, tzinfo=UTC)
    quote = Quote(
        chain=CHAIN,
        token_in="USD",
        token_out=TOKEN,
        side="buy",
        amount_in=Decimal("10"),
        amount_out=Decimal("10"),
        price=Decimal("1"),
        price_impact_pct=None,
        fee_usd=Decimal("0"),
        kind="exact_in",
        route=None,
        source=SourceRef(name="test", url=None, observed_at=observed_at),
    )
    order = Order(
        id="order-1",
        idempotency_key=value.idempotency_key,
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        amount_usd=Decimal("10"),
        quantity=Decimal("10"),
        quote=quote,
        risk_decision=RiskDecision(allowed=True, reasons=()),
    )
    fill = Fill(
        order_id=order.id,
        side="buy",
        quantity=Decimal("10"),
        price_usd=Decimal("1"),
        notional_usd=Decimal("10"),
        fee_usd=Decimal("0"),
    )
    return ExecutionResult(
        intent=value,
        status="filled",
        risk_decision=RiskDecision(allowed=True, reasons=()),
        quote=quote,
        order=order,
        fill=fill,
    )


class RecordingPipeline:
    def __init__(self) -> None:
        self.calls = 0

    async def run(self, value: Intent, **kwargs: object) -> ExecutionResult:
        self.calls += 1
        return result()


class PassingGate:
    def __init__(self) -> None:
        self.calls = 0

    def verify(self) -> object:
        self.calls += 1
        return verified_record()


class RefusingGate:
    def __init__(self) -> None:
        self.calls = 0

    def verify(self) -> object:
        self.calls += 1
        raise ValueError("no record for this build")


class NoneReturningGate:
    """A verifier that signals "not verified" without raising: it must still refuse."""

    def __init__(self) -> None:
        self.calls = 0

    def verify(self) -> object:
        self.calls += 1
        return None


class FalsyReturningGate:
    def __init__(self) -> None:
        self.calls = 0

    def verify(self) -> object:
        self.calls += 1
        return False


class EmptyRecordGate:
    """A record-shaped answer with an empty field is still not a verified record."""

    def __init__(self) -> None:
        self.calls = 0

    def verify(self) -> object:
        self.calls += 1
        return replace(verified_record(), build_hash="")


class RecordingReconciler:
    async def run(self) -> tuple[Reconciliation, ...]:
        return (Reconciliation("claim-1", "pending", "STATUS_UNKNOWN"),)


def test_live_without_a_gate_is_refused_at_construction() -> None:
    with pytest.raises(LiveGateRefused) as raised:
        LiveExecutionPipeline(pipeline=RecordingPipeline(), mode="live")
    assert raised.value.code == GATE_NOT_MET


@pytest.mark.asyncio
async def test_live_gate_is_checked_before_the_pipeline_runs() -> None:
    pipeline = RecordingPipeline()
    gate = RefusingGate()
    subject = LiveExecutionPipeline(pipeline=pipeline, mode="live", gate=gate)
    with pytest.raises(LiveGateRefused) as raised:
        await subject.run(intent())
    assert raised.value.code == GATE_NOT_MET
    assert gate.calls == 1 and pipeline.calls == 0


@pytest.mark.asyncio
async def test_verified_live_runs_the_same_pipeline_and_tags_the_result() -> None:
    pipeline = RecordingPipeline()
    gate = PassingGate()
    subject = LiveExecutionPipeline(pipeline=pipeline, mode="live", gate=gate)
    tagged = await subject.run(intent())
    assert tagged.mode == "live" and tagged.result.status == "rejected"
    assert tagged.to_dict()["mode"] == "live"
    assert gate.calls == 1 and pipeline.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gate",
    [NoneReturningGate, FalsyReturningGate, EmptyRecordGate],
    ids=["returns-none", "returns-false", "empty-record-field"],
)
async def test_a_gate_that_does_not_raise_on_failure_still_refuses(
    gate: type[NoneReturningGate | FalsyReturningGate | EmptyRecordGate],
) -> None:
    pipeline = RecordingPipeline()
    verifier = gate()
    subject = LiveExecutionPipeline(pipeline=pipeline, mode="live", gate=verifier)
    with pytest.raises(LiveGateRefused) as raised:
        await subject.run(intent())
    assert raised.value.code == GATE_NOT_MET
    assert verifier.calls == 1 and pipeline.calls == 0


@pytest.mark.asyncio
async def test_a_tagged_result_publishes_the_order_id_and_no_mislabelled_fill_id() -> None:
    tagged = ModeTaggedResult(mode="live", result=filled_result())
    read_model = tagged.to_dict()
    assert read_model["order_id"] == "order-1"
    assert "fill_id" not in read_model


@pytest.mark.asyncio
async def test_paper_runs_without_a_gate_and_is_tagged_paper() -> None:
    pipeline = RecordingPipeline()
    subject = LiveExecutionPipeline(pipeline=pipeline, mode="paper")
    tagged = await subject.run(intent())
    assert tagged.mode == "paper" and tagged.to_dict()["mode"] == "paper"
    assert pipeline.calls == 1


@pytest.mark.asyncio
async def test_reconciliation_rows_carry_the_mode() -> None:
    subject = LiveExecutionPipeline(
        pipeline=RecordingPipeline(),
        mode="live",
        gate=PassingGate(),
        reconciler=RecordingReconciler(),  # type: ignore[arg-type]
    )
    rows = await subject.reconcile()
    assert len(rows) == 1 and rows[0].mode == "live"
    assert rows[0].to_dict()["outcome"] == "pending"
