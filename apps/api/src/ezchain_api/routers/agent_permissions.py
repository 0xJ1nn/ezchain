# SPDX-License-Identifier: AGPL-3.0-or-later
"""Permission-mode API: read the current mode and limits, or change them as a person."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..actor import ACTOR_HUMAN, PrincipalLike, from_principal
from ..config import Settings, get_settings
from ..deps import get_session
from ..services import agent_permissions, agent_pin

router = APIRouter(prefix="/api/v1/agent", tags=["agent-permissions"])


class ModeIn(BaseModel):
    mode: Literal["ask", "auto", "bypass", "read_only"]
    user_id: str | None = None
    # Write-only: never echoed, never serialized into a response or a schema example.
    pin: str | None = Field(default=None, repr=False, json_schema_extra={"writeOnly": True})


class PinIn(BaseModel):
    pin: str = Field(repr=False, json_schema_extra={"writeOnly": True})
    current_pin: str | None = Field(default=None, repr=False, json_schema_extra={"writeOnly": True})


def _refusal(exc: agent_permissions.PermissionError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def _pin_refusal(exc: agent_pin.PinError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def _caller(request: Request) -> tuple[str, PrincipalLike | None]:
    principal = getattr(request.state, "principal", None)
    return (getattr(principal, "subject", "") or ""), principal


def _user(request: Request, settings: Settings, requested: str | None = None) -> str:
    subject, principal = _caller(request)
    actor = from_principal(principal)
    # Only a person may name another owner; an agent always reads and changes its own mode.
    if requested and actor.kind == ACTOR_HUMAN:
        return requested
    return actor.principal or subject or settings.workspace_id


@router.get("/permission-mode")
def read_mode(
    request: Request,
    user_id: str | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    return agent_permissions.to_dict(session, _user(request, settings, user_id), settings)


@router.put("/permission-mode")
def change_mode(
    payload: ModeIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    principal = getattr(request.state, "principal", None)
    try:
        return agent_permissions.set_mode(
            session,
            user=_user(request, settings, payload.user_id),
            mode=payload.mode,
            actor=from_principal(principal),
            settings=settings,
            pin=payload.pin,
        )
    except agent_permissions.PermissionError as exc:
        raise _refusal(exc) from exc


@router.get("/pin")
def read_pin(
    request: Request,
    user_id: str | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Whether a PIN is set. The hash is never returned, and no digit is hinted at."""
    return agent_pin.status(session, _user(request, settings, user_id))


@router.put("/pin")
def set_pin(
    payload: PinIn,
    request: Request,
    user_id: str | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Set or replace the caller's PIN. A person only; replacing proves the current one."""
    principal = getattr(request.state, "principal", None)
    user = _user(request, settings, user_id)
    try:
        agent_pin.set_pin(
            session,
            user=user,
            pin=payload.pin,
            current_pin=payload.current_pin,
            actor=from_principal(principal),
        )
    except agent_pin.PinError as exc:
        raise _pin_refusal(exc) from exc
    return {**agent_pin.status(session, user), "code": "PERMISSION_PIN_SET"}


@router.delete("/pin")
def clear_pin(
    payload: PinIn,
    request: Request,
    user_id: str | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Clear the caller's PIN after proving it. A person only."""
    principal = getattr(request.state, "principal", None)
    user = _user(request, settings, user_id)
    try:
        agent_pin.clear_pin(
            session,
            user=user,
            pin=payload.pin,
            actor=from_principal(principal),
        )
    except agent_pin.PinError as exc:
        raise _pin_refusal(exc) from exc
    return {**agent_pin.status(session, user), "code": "PERMISSION_PIN_CLEARED"}


@router.get("/permission-decisions")
def read_decisions(
    request: Request,
    user_id: str | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    user = _user(request, settings, user_id)
    return {"decisions": agent_permissions.list_decisions(session, user)}
