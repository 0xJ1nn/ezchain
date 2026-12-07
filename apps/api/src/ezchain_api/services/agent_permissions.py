# SPDX-License-Identifier: AGPL-3.0-or-later
"""Permission modes for agent work, with one writer and one decision function.

Modes are a lifecycle, not booleans. ``ask`` holds every configure or trade call for a
person, ``auto`` runs those inside the order limit and the agent's capped bucket,
``bypass`` runs them without asking but still inside the hard risk rails, and ``read_only``
refuses them. The kill switch is checked first and overrides every mode: new risk is refused,
and a reduce-only exit is queued for a person so the agent cannot fill while the switch says
it is stopped. Turning Bypass on is a person's held action and, when a PIN is set, it needs
that PIN: the PIN is verified here on the server, never by the caller.

A **trade** that is held is a durable ``order_approvals`` row: a person approves it and the
stored intent executes. A **configure** is not a persisted proposal — it changes what the
agent could later do — so a held configure is simply not applied: the caller gets
``PERMISSION_ASK`` and the person makes the change. Both outcomes are recorded in the one
decision log, so a mode change to money is replayable from persisted inputs.

The existing automation tier and its consent record remain the proof that a person opted in
to unattended execution. A mode never bypasses that consent: it can only make the gate
stricter. An unreadable or unknown mode fails closed to ``ask``.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..actor import ACTOR_AGENT, ACTOR_HUMAN, ACTOR_STRATEGY, OrderActor
from ..config import Settings
from ..models import AgentPermissionDecisionRow, AgentPermissionModeRow
from . import agent_pin
from .approvals import FULL_AUTO, ApprovalError, ordering_user, read_tier
from .system_flags import read_kill_switch

Mode = Literal["ask", "auto", "bypass", "read_only"]
Effect = Literal["read", "configure", "trade"]
Outcome = Literal["allow", "queue", "refuse"]

DEFAULT_MODE: Mode = "ask"
MODES: tuple[Mode, ...] = ("ask", "auto", "bypass", "read_only")
STATES: dict[Mode, str] = {
    "ask": "Wait for a person before a configure or trade call.",
    "auto": "Run configure calls and trades inside the order limit and bucket.",
    "bypass": "Run configure calls and trades without asking, inside the hard risk rails.",
    "read_only": "Refuse every configure or trade call.",
}
TRANSITIONS: dict[Mode, tuple[Mode, ...]] = {
    "ask": ("auto", "bypass", "read_only"),
    "auto": ("ask", "bypass", "read_only"),
    "bypass": ("ask", "auto", "read_only"),
    "read_only": ("ask",),
}
ACTIONS: dict[Mode, str] = {
    "ask": "Approve or reject the queued call.",
    "auto": "Watch the spend; reduce the limit or switch to ask.",
    "bypass": "Turn Bypass off when the task is done; the kill switch always wins.",
    "read_only": "Switch to ask to allow calls again.",
}


class PermissionError(ApprovalError):
    """A permission-mode refusal, carried as a typed API reason code.

    A missing or wrong PIN is an authentication refusal (403); the mode and transition
    errors keep the approval family's 409.
    """

    _FORBIDDEN = frozenset({"PERMISSION_PIN_REQUIRED", "PERMISSION_PIN_INVALID"})

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(code, message)
        if status_code is not None:
            self.status_code = status_code
        elif code in self._FORBIDDEN:
            self.status_code = 403


def normalize_mode(value: object) -> Mode:
    """Read old or unknown values as the safe default; new writes use a canonical token."""
    return value if value in MODES else DEFAULT_MODE


def decide(
    *,
    mode: Mode,
    effect: Effect,
    limit_usd: Decimal,
    amount_usd: Decimal | None = None,
    kill_switch_active: bool = False,
    exit_only: bool = False,
) -> tuple[Outcome, str]:
    """The one decision function. It never reads state and never moves money.

    A reduce-only exit adds no risk, but the kill switch stops the agent: the exit is queued
    so a person still sees it instead of a stranded position, and never filled in auto. Any
    other refusal of an exit becomes a queue for the same reason. A configure queue is a
    hold, not a durable proposal: the write does not happen and the person makes the change.
    """
    if kill_switch_active and exit_only:
        return "queue", "KILL_SWITCH_ACTIVE"
    if kill_switch_active:
        return "refuse", "KILL_SWITCH_ACTIVE"
    if effect == "read":
        return "allow", "PERMISSION_READ"
    mode = normalize_mode(mode)
    if mode == "read_only":
        # Read only refuses a configure or trade, but an exit is queued rather than left
        # stranded: the same rule as any other refusal of a reduce-only call.
        if exit_only:
            return "queue", "PERMISSION_READ_ONLY"
        return "refuse", "PERMISSION_READ_ONLY"
    if mode == "ask":
        return "queue", "PERMISSION_ASK"
    if mode == "bypass":
        # Bypass never asks and is not bounded by the auto order limit. The hard rails
        # are downstream and unchanged: the risk gate, the bucket, the kill switch and
        # the integrity checks all still refuse, and nothing here can widen them.
        return "allow", "PERMISSION_BYPASS"
    if effect == "configure":
        return "allow", "PERMISSION_AUTO"
    if amount_usd is not None and amount_usd > limit_usd:
        return "queue", "PERMISSION_LIMIT_EXCEEDED"
    return "allow", "PERMISSION_AUTO"


class ConfigureError(ApprovalError):
    """A held configure call, carried as the typed ``PERMISSION_ASK`` refusal.

    A configure changes what an agent could later do, so a held one is not persisted as a
    proposal to replay: it is simply not applied. The caller sees the same reason code the
    decision log records, so the hold and the refusal translate and test the same way.
    """

    status_code = 409


def requires_automation_gate(placed_by: OrderActor) -> bool:
    """Whether this actor's call is automation whose user must have consented.

    The gate keys on the automation, not the actor label: a direct agent call is
    automation; a strategy call is automation unless a person created the strategy. An
    unknown strategy provenance is automation too, because fail-closed is the only safe
    reading of a row that cannot say who wrote it.
    """
    if placed_by.kind == ACTOR_AGENT:
        return True
    if placed_by.kind == ACTOR_STRATEGY:
        return placed_by.creator_kind != ACTOR_HUMAN
    return False


def gate_configure(
    session: Session,
    *,
    actor: OrderActor,
    settings: Settings,
    change: str,
) -> None:
    """Decide one configure call before it writes.

    ``change`` names the surface the caller is about to write (for example
    ``"strategy.create"``) so the decision log says what was held. A person's own call and
    an unattributed one are not automation and pass; an agent is judged by its owner's mode.
    The kill switch is read here too: an unreadable switch is unknown, and unknown is not
    released, so a configure is refused ``KILL_SWITCH_UNAVAILABLE`` rather than applied.
    """
    if not requires_automation_gate(actor):
        return
    user = ordering_user(actor, settings)
    mode = mode_for(session, user, settings)
    try:
        kill_switch_active: bool | None = read_kill_switch(session, settings).active
    except Exception:  # noqa: BLE001 - unknown is not "released"
        kill_switch_active = None
    if kill_switch_active is None:
        result: tuple[Outcome, str] = ("refuse", "KILL_SWITCH_UNAVAILABLE")
    else:
        result = decide(
            mode=mode,
            effect="configure",
            limit_usd=settings.max_order_usd,
            kill_switch_active=kill_switch_active,
        )
    outcome, code = result
    record_decision(
        session,
        user=user,
        effect="configure",
        mode=mode,
        outcome=outcome,
        code=code,
    )
    session.commit()
    if outcome != "allow":
        raise ConfigureError(code, f"configure {change!r} was not applied: {code}")


def configure_http(exc: ConfigureError) -> HTTPException:
    """The one route-level translation of a configure refusal, so every surface agrees."""
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def mode_for(session: Session, user: str, settings: Settings) -> Mode:
    """The stored mode, or the consented automation tier before one was ever set.

    A user who already opted into unattended execution keeps that behavior: with no mode
    row, ``auto`` follows a consented full-auto tier and everything else reads as ``ask``.
    Unreadable state fails closed to ``ask``.
    """
    try:
        row = session.get(AgentPermissionModeRow, user)
        if row is not None:
            return normalize_mode(row.mode)
        return "auto" if read_tier(session, settings, user) == FULL_AUTO else DEFAULT_MODE
    except Exception:  # noqa: BLE001 - a permission read must fail closed
        # Do not roll back here: inside ``place_order`` the caller owns this transaction and
        # a rollback would discard the order claim and intent row while the code continues
        # against stale objects. An unreadable read fails closed to ``ask`` on its own.
        return DEFAULT_MODE


def limits(settings: Settings) -> dict[str, object]:
    """The limit an auto call is measured against, from the one config home."""
    return {
        "max_order_usd": str(settings.max_order_usd),
        "modes": list(MODES),
        "actions": dict(ACTIONS),
    }


def to_dict(session: Session, user: str, settings: Settings) -> dict[str, object]:
    return {
        "user_id": user,
        "mode": mode_for(session, user, settings),
        "pin_set": agent_pin.is_set(session, user),
        **limits(settings),
        "as_of": datetime.now().astimezone().isoformat(),
    }


def set_mode(
    session: Session,
    *,
    user: str,
    mode: str,
    actor: OrderActor,
    settings: Settings,
    pin: str | None = None,
    now: datetime | None = None,
) -> dict[str, object]:
    """One writer. A person only; a mode unknown to the machine is refused.

    Entering Bypass is the one transition that can turn off every question, so it needs the
    person's PIN when one is set. The verification is here, on the server, against the
    stored hash; a caller cannot mark itself verified.
    """
    if actor.kind != ACTOR_HUMAN:
        raise PermissionError("PERMISSION_REQUIRES_PERSON", "a person must change the mode")
    if mode not in MODES:
        raise PermissionError("PERMISSION_MODE_UNKNOWN", f"unknown mode {mode!r}")
    current = mode_for(session, user, settings)
    if mode != current and mode not in TRANSITIONS[current]:
        raise PermissionError("PERMISSION_TRANSITION_INVALID", f"cannot move {current} to {mode}")
    if mode == "bypass" and current != "bypass":
        try:
            agent_pin.require(session, user, pin)
        except agent_pin.PinError as exc:
            raise PermissionError(exc.code, str(exc), status_code=exc.status_code) from exc
    moment = now or datetime.now().astimezone()
    row = session.get(AgentPermissionModeRow, user)
    if row is None:
        row = AgentPermissionModeRow(
            user_id=user,
            mode=mode,
            updated_at=moment,
            updated_by_kind=actor.kind,
            updated_by_id=actor.id,
        )
        session.add(row)
    else:
        row.mode = mode
        row.updated_at = moment
        row.updated_by_kind = actor.kind
        row.updated_by_id = actor.id
    session.commit()
    return to_dict(session, user, settings)


def record_decision(
    session: Session,
    *,
    user: str,
    effect: Effect,
    mode: Mode,
    outcome: Outcome,
    code: str,
    amount_usd: Decimal | None = None,
    order_id: str | None = None,
    now: datetime | None = None,
) -> None:
    """Append one decision so a mode change to money is replayable from persisted inputs."""
    session.add(
        AgentPermissionDecisionRow(
            user_id=user,
            effect=effect,
            mode=mode,
            outcome=outcome,
            code=code,
            amount_usd=amount_usd,
            order_id=order_id,
            created_at=now or datetime.now().astimezone(),
        )
    )


def list_decisions(session: Session, user: str, limit: int = 50) -> list[dict[str, object]]:
    rows = session.scalars(
        select(AgentPermissionDecisionRow)
        .where(AgentPermissionDecisionRow.user_id == user)
        .order_by(AgentPermissionDecisionRow.created_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": row.id,
            "effect": row.effect,
            "mode": row.mode,
            "outcome": row.outcome,
            "code": row.code,
            "amount_usd": None if row.amount_usd is None else str(row.amount_usd),
            "order_id": row.order_id,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


__all__ = [
    "ACTIONS",
    "DEFAULT_MODE",
    "MODES",
    "STATES",
    "TRANSITIONS",
    "ConfigureError",
    "PermissionError",
    "configure_http",
    "decide",
    "gate_configure",
    "limits",
    "list_decisions",
    "mode_for",
    "normalize_mode",
    "record_decision",
    "requires_automation_gate",
    "set_mode",
    "to_dict",
]
