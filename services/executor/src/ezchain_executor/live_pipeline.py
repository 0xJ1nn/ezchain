# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live mode wrapper: a signed gate before the one pipeline, and a tagged result.

Paper and live share :class:`ExecutionPipeline`; only the gate, the custodian and the venue
differ. This wrapper does not fork the pipeline. It refuses a live run before any stage
when no gate verifier is configured, when the verifier raises, or when it returns anything
that is not a verified gate record, then returns the pipeline's own result with the mode it
was computed in stamped on the outside. A caller that cannot name its mode gets no number to
render.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

from ezchain_core import ExecutionResult, Intent
from ezchain_core.reason_codes import GATE_NOT_MET

from .outbox import Reconciler, Reconciliation

Mode = Literal["paper", "live"]


class LiveGateRefused(RuntimeError):
    """Live mode did not start. The code is the one the pipeline records."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = GATE_NOT_MET


@runtime_checkable
class LiveGateVerifier(Protocol):
    """The signed gate record check, supplied by the caller that owns the build."""

    def verify(self) -> object: ...


@runtime_checkable
class VerifiedGateRecord(Protocol):
    """A gate record that has been checked. Shape only, so a falsy answer is not a pass.

    The verifier returns the record it verified; :func:`verify_gate` refuses anything that
    does not carry every field, which is a stronger test than a truthy return and cannot be
    satisfied by ``True``, ``None`` or an empty object.
    """

    build_hash: str
    checklist_version: str
    approver: str
    approved_at: datetime
    fingerprint: str


def verify_gate(gate: LiveGateVerifier) -> VerifiedGateRecord:
    """Call the verifier and refuse unless it returns a verified gate record.

    ``verify()`` is typed loosely because the caller owns the shape. Discarding its answer
    made the gate fail open: a verifier that signalled "not verified" by returning a falsy
    value still ran the pipeline. An integrity check fails closed, so a missing result, a
    non-record, or a record with an empty field is a refusal like any other.
    """
    try:
        record = gate.verify()
    except Exception as exc:  # noqa: BLE001 - an unverified gate is not a gate
        raise LiveGateRefused("the signed live gate record was not verified") from exc
    if record is None or not isinstance(record, VerifiedGateRecord):
        raise LiveGateRefused("the gate verifier returned no verified record")
    for field_name in ("build_hash", "checklist_version", "approver", "fingerprint"):
        if not isinstance(getattr(record, field_name), str) or not getattr(record, field_name):
            raise LiveGateRefused(f"the verified gate record has no {field_name}")
    if not isinstance(record.approved_at, datetime):
        raise LiveGateRefused("the verified gate record has no approved_at")
    return record


@runtime_checkable
class PipelinePort(Protocol):
    """The reference pipeline's one entry point."""

    async def run(self, intent: Intent, **kwargs: Any) -> ExecutionResult: ...


@dataclass(frozen=True)
class ModeTaggedResult:
    """A pipeline result that cannot be read without knowing which book it belongs to."""

    mode: Mode
    result: ExecutionResult

    def to_dict(self) -> dict[str, Any]:
        """A read model with its mode, never a bare number for the UI to mislabel."""
        # A Fill has no identifier of its own: its only identity is the order it confirms.
        # Publishing `fill_id` as the order id put a second name on one number in the read
        # model whose whole point is that a number cannot be mislabelled.
        return {
            "mode": self.mode,
            "status": self.result.status,
            "reason": self.result.reason,
            "order_id": self.result.order.id if self.result.order is not None else None,
        }


@dataclass
class LiveExecutionPipeline:
    """Run the one pipeline after the gate check, with a mode-tagged result."""

    pipeline: PipelinePort
    mode: Mode = "paper"
    gate: LiveGateVerifier | None = None
    reconciler: Reconciler | None = None

    def __post_init__(self) -> None:
        if self.mode == "live" and self.gate is None:
            raise LiveGateRefused("live mode needs a signed gate verifier before any order runs")

    async def run(self, intent: Intent, **kwargs: Any) -> ModeTaggedResult:
        """Verify the gate for live, then run the same pipeline paper uses."""
        if self.mode == "live":
            assert self.gate is not None  # narrowed by __post_init__
            verify_gate(self.gate)
        result = await self.pipeline.run(intent, **kwargs)
        return ModeTaggedResult(mode=self.mode, result=result)

    async def reconcile(self) -> tuple[ModeTaggedReconciliation, ...]:
        """Reconcile old claims against venue state, with each row tagged with its mode."""
        if self.reconciler is None:
            return ()
        rows = await self.reconciler.run()
        return tuple(ModeTaggedReconciliation(mode=self.mode, row=row) for row in rows)


@dataclass(frozen=True)
class ModeTaggedReconciliation:
    """A reconciliation observation with the book it was computed in."""

    mode: Mode
    row: Reconciliation

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "attempt_id": self.row.attempt_id,
            "outcome": self.row.outcome,
            "reason": self.row.reason,
        }


__all__ = [
    "LiveExecutionPipeline",
    "LiveGateRefused",
    "LiveGateVerifier",
    "Mode",
    "ModeTaggedReconciliation",
    "ModeTaggedResult",
    "PipelinePort",
    "VerifiedGateRecord",
    "verify_gate",
]
