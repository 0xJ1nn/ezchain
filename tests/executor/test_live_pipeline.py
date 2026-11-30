"""Live mode is gated before the one pipeline, and every result says which book it is.

The gate verifier is injected by the caller that owns the build; no record, signature or key
is read here. A fake pipeline stands in for the reference pipeline so the refusal can be
proved to happen before any order stage runs.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from ezchain_core import ExecutionResult, Intent, RiskDecision
from ezchain_core.reason_codes import GATE_NOT_MET
from ezchain_executor import LiveExecutionPipeline, LiveGateRefused
from ezchain_executor.outbox import Reconciliation

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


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
        return object()


class RefusingGate:
    def __init__(self) -> None:
        self.calls = 0

    def verify(self) -> object:
        self.calls += 1
        raise ValueError("no record for this build")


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
