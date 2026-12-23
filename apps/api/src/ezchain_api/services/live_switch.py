# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instance-level live readiness, and the paper/live switch request.

The execution mode is server-derived (:mod:`ezchain_api.mode`); this service never flips
a process setting. It computes the checks a switch must pass, names the first one that
fails, and asks an injected applier only when every check passed. In this build the
shipped check is ``LIVE_EXECUTOR_SHIPPED`` (False), so a real deployment always refuses
live and names exactly that.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ezchain_core import from_minor_units, utcnow
from ezchain_core.reason_codes import (
    GATE_NOT_MET,
    KILL_SWITCH_ACTIVE,
    KILL_SWITCH_UNAVAILABLE,
    QUOTE_STALE,
    RECONCILE_DRIFT,
    RECONCILE_UNVERIFIED,
    RISK_ACK_REQUIRED,
    SIMULATION_FAILED,
)

from ..config import Settings
from ..mode import LIVE_EXECUTOR_SHIPPED, LiveGateRefused, mode_status
from ..models import MarketSnapshotRow
from . import reconciliation
from .system_flags import read_kill_switch

SwitchTarget = Literal["paper", "live"]


@dataclass(frozen=True)
class ReadinessCheck:
    """One reason the instance may or may not start live. It carries no key material."""

    id: str
    label: str
    ok: bool
    detail: str
    reason_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "ok": self.ok,
            "detail": self.detail,
            "reason_code": self.reason_code,
        }


@dataclass(frozen=True)
class LiveReadinessReport:
    """Every check, in the order the switch reads them, plus the effective live limits."""

    mode: str
    checks: tuple[ReadinessCheck, ...]
    limits: dict[str, Any]

    @property
    def ready(self) -> bool:
        return all(check.ok for check in self.checks)

    @property
    def failed(self) -> ReadinessCheck | None:
        return next((check for check in self.checks if not check.ok), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "ready": self.ready,
            "failed_check": self.failed.id if self.failed is not None else None,
            "checks": [check.to_dict() for check in self.checks],
            "limits": self.limits,
        }


def _aware(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def quote_source_check(
    session: Session, settings: Settings, *, now: datetime | None = None
) -> ReadinessCheck:
    """A quote source has reported recently enough to price an order."""
    newest = session.scalar(select(func.max(MarketSnapshotRow.observed_at)))
    if newest is None:
        return ReadinessCheck(
            id="quote_source",
            label="Fresh quote source",
            ok=False,
            detail="no quote has been observed yet",
            reason_code=QUOTE_STALE,
        )
    age = (now or utcnow()) - _aware(newest)
    if age > timedelta(seconds=settings.max_quote_age_seconds):
        return ReadinessCheck(
            id="quote_source",
            label="Fresh quote source",
            ok=False,
            detail=(
                f"the newest quote is {int(age.total_seconds())}s old; "
                f"the budget is {settings.max_quote_age_seconds}s"
            ),
            reason_code=QUOTE_STALE,
        )
    return ReadinessCheck(
        id="quote_source",
        label="Fresh quote source",
        ok=True,
        detail=f"the newest quote is {int(age.total_seconds())}s old",
    )


def simulation_check(settings: Settings) -> ReadinessCheck:
    """Every chain enabled for live has a read-only RPC the simulator can use."""
    chains = list(settings.live_enabled_chains)
    if not chains:
        return ReadinessCheck(
            id="transaction_simulation",
            label="Transaction simulation",
            ok=False,
            detail="no chain is enabled for live, so nothing can be simulated",
            reason_code=SIMULATION_FAILED,
        )
    missing = [chain for chain in chains if chain not in settings.chain_rpc_urls]
    if missing:
        return ReadinessCheck(
            id="transaction_simulation",
            label="Transaction simulation",
            ok=False,
            detail=f"no read-only RPC is configured for {', '.join(sorted(missing))}",
            reason_code=SIMULATION_FAILED,
        )
    return ReadinessCheck(
        id="transaction_simulation",
        label="Transaction simulation",
        ok=True,
        detail=f"a read-only RPC is configured for {', '.join(sorted(chains))}",
    )


def reconciliation_check(session: Session) -> ReadinessCheck:
    """The ledger reconciles: no drift, no seal mismatch, no unreadable book."""
    try:
        report = reconciliation.reconciliation(session)
    except Exception:  # noqa: BLE001 - an unreadable reconciliation is not a clean one
        return ReadinessCheck(
            id="reconciliation",
            label="Reconciliation",
            ok=False,
            detail="the reconciliation report could not be computed",
            reason_code=RECONCILE_UNVERIFIED,
        )
    if not report["ok"]:
        failing = sorted(str(check["id"]) for check in report["checks"] if not check["ok"])
        return ReadinessCheck(
            id="reconciliation",
            label="Reconciliation",
            ok=False,
            detail=f"reconciliation is not clean: {', '.join(failing)}",
            reason_code=RECONCILE_DRIFT,
        )
    return ReadinessCheck(
        id="reconciliation",
        label="Reconciliation",
        ok=True,
        detail=f"{len(report['checks'])} reconciliation checks are clean",
    )


def kill_switch_check(session: Session, settings: Settings) -> ReadinessCheck:
    """The operator's stop is readable, and it is not already stopping trading."""
    try:
        state = read_kill_switch(session, settings)
    except Exception:  # noqa: BLE001 - an unreadable switch is not an off switch
        return ReadinessCheck(
            id="kill_switch",
            label="Reachable kill switch",
            ok=False,
            detail="the kill switch state could not be read",
            reason_code=KILL_SWITCH_UNAVAILABLE,
        )
    if state.active:
        return ReadinessCheck(
            id="kill_switch",
            label="Reachable kill switch",
            ok=False,
            detail="the kill switch is armed; trading is stopped",
            reason_code=KILL_SWITCH_ACTIVE,
        )
    return ReadinessCheck(
        id="kill_switch",
        label="Reachable kill switch",
        ok=True,
        detail="the kill switch is readable and released",
    )


def live_gate_check(settings: Settings) -> ReadinessCheck:
    """The signed gate record for this exact build verifies."""
    status = mode_status(settings)
    if status["live_available"]:
        return ReadinessCheck(
            id="live_gate",
            label="Signed live gate record",
            ok=True,
            detail="a signed gate record for this build verified",
        )
    return ReadinessCheck(
        id="live_gate",
        label="Signed live gate record",
        ok=False,
        detail=str(status["live_blocked_reason"]),
        reason_code=GATE_NOT_MET,
    )


def shipped_check() -> ReadinessCheck:
    """The key-holding executor is in this build. The owner flips this, never a worker."""
    if LIVE_EXECUTOR_SHIPPED:
        return ReadinessCheck(
            id="live_executor_shipped",
            label="Live executor shipped",
            ok=True,
            detail="the live executor is shipped in this build",
        )
    return ReadinessCheck(
        id="live_executor_shipped",
        label="Live executor shipped",
        ok=False,
        detail="the live executor is not shipped in this build",
        reason_code=GATE_NOT_MET,
    )


def _usd(minor: int) -> str:
    """A minor-unit amount as a plain dollar string; the UI never scales it itself."""
    return format(from_minor_units(minor).normalize(), "f")


def _cap(minor: int) -> str | None:
    """An unconfigured live cap is unset, not a $0 limit the executor would refuse.

    ``ezchain_core.live_limits`` treats zero as not configured, so printing "0" here
    would show a limit that does not exist. The UI renders ``None`` as unset.
    """
    return None if minor == 0 else _usd(minor)


def _limits(settings: Settings) -> dict[str, Any]:
    """The effective live budget, printed as dollars so the UI cannot mis-scale minors."""
    return {
        "live_max_order_usd": _cap(settings.live_max_order_minor),
        "live_max_daily_notional_usd": _cap(settings.live_max_daily_notional_minor),
        "live_max_daily_loss_usd": _cap(settings.live_max_daily_loss_minor),
        "live_enabled_chains": list(settings.live_enabled_chains),
        "risk_max_order_usd": str(settings.max_order_usd),
        "risk_max_position_usd": str(settings.max_position_usd),
        "risk_max_daily_loss_usd": str(settings.max_daily_loss_usd),
    }


def _live_checks(settings: Settings) -> tuple[ReadinessCheck, ...]:
    """The live service's own preconditions, read from the code that enforces them."""
    from . import live_execution

    labels = {
        "live_venue": "Live venue",
        "live_outbox": "Durable outbox",
        "vault_daemon": "Signer process",
    }
    return tuple(
        ReadinessCheck(
            id=item.id,
            label=labels[item.id],
            ok=item.ok,
            detail=item.detail,
            reason_code=item.reason_code,
        )
        for item in (
            live_execution.venue_precondition(settings),
            live_execution.outbox_precondition(settings),
            live_execution.signer_precondition(settings),
        )
    )


def live_readiness(
    session: Session, settings: Settings, *, now: datetime | None = None
) -> LiveReadinessReport:
    """The one place the switch's checks are assembled, in a fixed order."""
    checks = (
        quote_source_check(session, settings, now=now),
        simulation_check(settings),
        *_live_checks(settings),
        reconciliation_check(session),
        kill_switch_check(session, settings),
        live_gate_check(settings),
        shipped_check(),
    )
    return LiveReadinessReport(
        mode=mode_status(settings)["execution"], checks=checks, limits=_limits(settings)
    )


@dataclass(frozen=True)
class SwitchDecision:
    """What the request may do, and which check stops it. Never a bare boolean."""

    target: SwitchTarget
    granted: bool
    mode: str
    switched: bool
    failed_check: str | None
    reason_code: str | None
    message: str
    checks: tuple[ReadinessCheck, ...]
    limits: dict[str, Any]

    @property
    def ready(self) -> bool:
        """The readiness verdict the decision was made on; the UI never recomputes it."""
        return all(check.ok for check in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "granted": self.granted,
            "ready": self.ready,
            "mode": self.mode,
            "switched": self.switched,
            "failed_check": self.failed_check,
            "reason_code": self.reason_code,
            "message": self.message,
            "checks": [check.to_dict() for check in self.checks],
            "limits": self.limits,
        }


class LiveSwitch:
    """Decide a switch request, applying only when every check passed.

    ``apply`` takes the running mode and the requested one, and is the one seam a
    deployment could use to change its mode. The production composition passes one that
    changes nothing: a mode is a configuration of the process, not a browser action.
    """

    def __init__(
        self,
        readiness: Callable[[], LiveReadinessReport],
        apply: Callable[[str, SwitchTarget], str],
    ) -> None:
        self.readiness = readiness
        self.apply = apply

    def request(self, target: SwitchTarget, *, acknowledge_risk: bool) -> SwitchDecision:
        report = self.readiness()
        if target == "paper":
            mode = self.apply(report.mode, "paper")
            return SwitchDecision(
                target="paper",
                granted=True,
                mode=mode,
                switched=mode != report.mode,
                failed_check=None,
                reason_code=None,
                message="this instance trades on paper; nothing changed"
                if mode == report.mode
                else "returned to paper; no state was lost",
                checks=report.checks,
                limits=report.limits,
            )
        if not acknowledge_risk:
            return SwitchDecision(
                target="live",
                granted=False,
                mode=report.mode,
                switched=False,
                failed_check="risk_acknowledged",
                reason_code=RISK_ACK_REQUIRED,
                message="the risk notice must be acknowledged before live",
                checks=report.checks,
                limits=report.limits,
            )
        failed = report.failed
        if failed is not None:
            return SwitchDecision(
                target="live",
                granted=False,
                mode=report.mode,
                switched=False,
                failed_check=failed.id,
                reason_code=failed.reason_code,
                message=f"{failed.label}: {failed.detail}",
                checks=report.checks,
                limits=report.limits,
            )
        mode = self.apply(report.mode, "live")
        return SwitchDecision(
            target="live",
            granted=True,
            mode=mode,
            switched=mode != report.mode,
            failed_check=None,
            reason_code=None,
            message="every readiness check passed",
            checks=report.checks,
            limits=report.limits,
        )


def no_runtime_switch(running: str, target: SwitchTarget) -> str:
    """The shipped applier: it changes no mode, and never says that it did.

    Asking a paper process for paper is a no-op. Everything else needs a restart: a live
    start takes ``EZCHAIN_EXECUTION_MODE=live`` and a signed gate record for the build,
    and a live process that is asked for paper keeps running live until it is restarted,
    so the request is refused and names the stop that works immediately.
    """
    if target == "live":
        raise LiveGateRefused("a live start is a deployment change, not a runtime switch")
    if running != "paper":
        raise LiveGateRefused(
            "this process is still live; arm the kill switch to stop trading now, "
            "then restart it with EZCHAIN_EXECUTION_MODE=paper"
        )
    return "paper"


__all__ = [
    "LiveReadinessReport",
    "LiveSwitch",
    "ReadinessCheck",
    "SwitchDecision",
    "SwitchTarget",
    "kill_switch_check",
    "live_gate_check",
    "live_readiness",
    "no_runtime_switch",
    "quote_source_check",
    "reconciliation_check",
    "shipped_check",
    "simulation_check",
]
