# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pairing console: mint a one-time code, redeem it, list and revoke devices.

Minting, listing and revoking are operator actions (admin). Redemption is the one open
route because a device has no credential yet: the code is the bearer secret, it expires in
five minutes and it works once. A device reads its own record at ``/me``; it can never
mint another credential or administer the deployment.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..deps import get_session
from ..models import PairedDeviceRow
from ..ownership import request_principal, require_owned
from ..services import device_pairing

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])

DeviceScope = Literal["read", "trade-paper", "approve"]


class PairingCodeIn(BaseModel):
    """What the owner grants: one scope, a label and optional resource bindings."""

    scope: DeviceScope
    label: str | None = Field(default=None, max_length=120)
    strategy_ids: list[str] = Field(default_factory=list, max_length=100)
    order_ids: list[str] = Field(default_factory=list, max_length=100)
    origin: str | None = Field(default=None, max_length=240)


class PairIn(BaseModel):
    code: str = Field(min_length=1, max_length=200)
    label: str | None = Field(default=None, max_length=120)


def _pepper(settings: Settings) -> str | None:
    return None if settings.api_key_pepper is None else settings.api_key_pepper.get_secret_value()


def _refusal(exc: device_pairing.DeviceError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": exc.retryable},
    )


@router.post("/pairing-codes", status_code=201)
def mint_pairing_code(
    payload: PairingCodeIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Mint a single-use code. The code is shown once and never stored in plaintext."""
    if settings.environment == "prod" and settings.api_key_pepper is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "API_KEY_PEPPER_REQUIRED",
                "message": "set EZCHAIN_API_KEY_PEPPER before pairing devices in production",
                "retryable": False,
            },
        )
    principal = request_principal(request)
    owner = principal.subject if principal is not None else settings.workspace_id
    origin = payload.origin or str(request.base_url).rstrip("/")
    row, code = device_pairing.mint_code(
        session,
        owner=owner,
        scope=payload.scope,
        gateway_origin=origin,
        label=payload.label,
        strategy_ids=payload.strategy_ids,
        order_ids=payload.order_ids,
        pepper=_pepper(settings),
    )
    return device_pairing.public_code(row, code)


@router.post("/pair", status_code=201)
def pair_device(
    payload: PairIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Redeem a code once. The device token is returned here and never again."""
    try:
        device, token = device_pairing.redeem(
            session, code=payload.code, label=payload.label, pepper=_pepper(settings)
        )
    except device_pairing.DeviceError as exc:
        raise _refusal(exc) from exc
    return {
        "device": device_pairing.public_device(device),
        "token": token,
        "warning": "store this token now; it cannot be shown again",
    }


@router.get("")
def list_paired_devices(
    request: Request, session: Session = Depends(get_session)
) -> list[dict[str, Any]]:
    """The operator view. A scoped key sees only the devices its own subject paired."""
    principal = request_principal(request)
    owner = None if principal is None or principal.legacy else principal.subject
    return [
        device_pairing.public_device(row) for row in device_pairing.list_devices(session, owner)
    ]


@router.get("/me")
def read_own_device(request: Request, session: Session = Depends(get_session)) -> dict[str, Any]:
    """A paired device's own record: label, scope, bindings and timestamps."""
    principal = request_principal(request)
    device_id = getattr(principal, "device_id", None)
    row = session.get(PairedDeviceRow, device_id) if device_id else None
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "DEVICE_NOT_FOUND",
                "message": "this request is not from a paired device",
                "retryable": False,
            },
        )
    return device_pairing.public_device(row)


@router.delete("/{device_id}", status_code=204)
def revoke_paired_device(
    device_id: str, request: Request, session: Session = Depends(get_session)
) -> Response:
    """Revoke one device. Its next request and next stream connection are refused."""
    row = session.get(PairedDeviceRow, device_id)
    if row is not None:
        require_owned(request_principal(request), row.owner, resource="device")
    if not device_pairing.revoke_device(session, device_id):
        raise HTTPException(
            status_code=404,
            detail={
                "code": "DEVICE_NOT_FOUND",
                "message": "unknown or revoked device",
                "retryable": False,
            },
        )
    return Response(status_code=204)


__all__ = ["PairIn", "PairingCodeIn", "router"]
