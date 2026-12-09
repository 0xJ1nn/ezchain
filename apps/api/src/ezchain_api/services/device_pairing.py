# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pair a device with a one-time code and hold it to one narrow scope.

A paired device is not an account and not a deployment token. The owner mints a code that
names the gateway origin and expires in five minutes; redeeming it once issues a labelled
credential carrying exactly one of three scopes:

* ``read`` — read models and stream subscriptions;
* ``trade-paper`` — paper orders and read-only previews;
* ``approve`` — a typed approve or reject on a queued order.

Resource bindings may confine the credential further to named strategies or orders. Only
hashes of the code and the credential are stored, the plaintext is shown once, and
revocation is a timestamp checked on the next request or stream connection.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import quote

from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session

from ezchain_core import utcnow

from ..models import DevicePairingCodeRow, PairedDeviceRow, new_id
from .api_keys import Principal, hash_token

CODE_PREFIX = "ezp_"
TOKEN_PREFIX = "ezd_"
DEVICE_SCOPES = frozenset({"read", "trade-paper", "approve"})
PAIRING_CODE_TTL_SECONDS = 300
LAST_SEEN_REFRESH_SECONDS = 60


class DeviceError(Exception):
    """A typed device failure. Subclasses carry the reason code and HTTP status."""

    code = ""
    status_code = 400
    retryable = False

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class PairingCodeInvalid(DeviceError):
    code = "DEVICE_PAIRING_CODE_INVALID"
    status_code = 401


class PairingCodeExpired(DeviceError):
    code = "DEVICE_PAIRING_CODE_EXPIRED"
    status_code = 401


class PairingCodeRedeemed(DeviceError):
    code = "DEVICE_PAIRING_CODE_REDEEMED"
    status_code = 409


class DeviceNotFound(DeviceError):
    code = "DEVICE_NOT_FOUND"
    status_code = 404


class DeviceScopeDenied(DeviceError):
    code = "DEVICE_SCOPE_DENIED"
    status_code = 403


class DeviceResourceNotBound(DeviceError):
    code = "DEVICE_RESOURCE_NOT_BOUND"
    status_code = 403


def normalize_scope(scope: str) -> str:
    if scope not in DEVICE_SCOPES:
        raise ValueError(f"unknown device scope {scope!r}")
    return scope


def _ids(values: Sequence[str] | None) -> list[str]:
    cleaned: list[str] = []
    for value in values or ():
        item = str(value).strip()
        if item and item not in cleaned:
            cleaned.append(item[:120])
    return cleaned


def mint_code(
    session: Session,
    *,
    owner: str,
    scope: str,
    gateway_origin: str,
    label: str | None = None,
    strategy_ids: Sequence[str] | None = None,
    order_ids: Sequence[str] | None = None,
    pepper: str | None = None,
    now: datetime | None = None,
) -> tuple[DevicePairingCodeRow, str]:
    """Mint a single-use code. The plaintext is returned once and never stored."""
    moment = now or utcnow()
    code = f"{CODE_PREFIX}{secrets.token_urlsafe(24)}"
    row = DevicePairingCodeRow(
        id=new_id(),
        code_hash=hash_token(code, pepper),
        owner=owner,
        gateway_origin=gateway_origin.rstrip("/")[:240],
        scope=normalize_scope(scope),
        label=(label or "").strip()[:120] or None,
        allowed_strategy_ids=_ids(strategy_ids),
        allowed_order_ids=_ids(order_ids),
        created_at=moment,
        expires_at=moment + timedelta(seconds=PAIRING_CODE_TTL_SECONDS),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row, code


def redeem(
    session: Session,
    *,
    code: str,
    label: str | None = None,
    pepper: str | None = None,
    now: datetime | None = None,
) -> tuple[PairedDeviceRow, str]:
    """Redeem a code once and return ``(device, plaintext token)``.

    The claim is a conditional update, so two devices racing the same code cannot both
    receive a credential: exactly one update touches the row and the other is refused.
    """
    moment = now or utcnow()
    row = session.scalar(
        select(DevicePairingCodeRow).where(
            DevicePairingCodeRow.code_hash == hash_token(code, pepper)
        )
    )
    if row is None:
        raise PairingCodeInvalid("the pairing code is not valid")
    if row.redeemed_at is not None:
        raise PairingCodeRedeemed("the pairing code has already been redeemed")
    expires = _aware(row.expires_at)
    if expires is not None and expires <= moment:
        raise PairingCodeExpired("the pairing code has expired")
    claimed = cast(
        CursorResult[Any],
        session.execute(
            update(DevicePairingCodeRow)
            .where(DevicePairingCodeRow.id == row.id, DevicePairingCodeRow.redeemed_at.is_(None))
            .values(redeemed_at=moment)
        ),
    )
    if claimed.rowcount != 1:
        session.rollback()
        raise PairingCodeRedeemed("the pairing code has already been redeemed")
    token = f"{TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    device = PairedDeviceRow(
        id=new_id(),
        owner=row.owner,
        label=(label or "").strip()[:120] or row.label,
        token_hash=hash_token(token, pepper),
        scope=row.scope,
        allowed_strategy_ids=list(row.allowed_strategy_ids or []),
        allowed_order_ids=list(row.allowed_order_ids or []),
        created_at=moment,
        last_seen_at=moment,
    )
    session.add(device)
    session.flush()
    session.execute(
        update(DevicePairingCodeRow)
        .where(DevicePairingCodeRow.id == row.id)
        .values(device_id=device.id)
    )
    session.commit()
    session.refresh(device)
    return device, token


def verify_token(
    session: Session, token: str, pepper: str | None = None, now: datetime | None = None
) -> PairedDeviceRow | None:
    """Resolve a device token to an active row; a revoked or unknown one is ``None``."""
    if not token.startswith(TOKEN_PREFIX):
        return None
    row = session.scalar(
        select(PairedDeviceRow).where(PairedDeviceRow.token_hash == hash_token(token, pepper))
    )
    if row is None or row.revoked_at is not None:
        return None
    moment = now or utcnow()
    last_seen = _aware(row.last_seen_at)
    if last_seen is None or (moment - last_seen).total_seconds() >= LAST_SEEN_REFRESH_SECONDS:
        row.last_seen_at = moment
        session.commit()
    return row


def principal(row: PairedDeviceRow) -> Principal:
    """The narrow principal a device credential names."""
    return Principal(
        subject=row.owner,
        scopes=frozenset(),
        key_id=row.id,
        device_id=row.id,
        device_scopes=frozenset({row.scope}),
        allowed_strategy_ids=frozenset(row.allowed_strategy_ids or []),
        allowed_order_ids=frozenset(row.allowed_order_ids or []),
    )


def list_devices(session: Session, owner: str | None = None) -> list[PairedDeviceRow]:
    query = select(PairedDeviceRow).order_by(PairedDeviceRow.created_at.desc())
    if owner is not None:
        query = query.where(PairedDeviceRow.owner == owner)
    return list(session.scalars(query).all())


def revoke_device(session: Session, device_id: str) -> bool:
    row = session.get(PairedDeviceRow, device_id)
    if row is None or row.revoked_at is not None:
        return False
    row.revoked_at = utcnow()
    session.commit()
    return True


def permits(
    device: Principal | None, *, order_id: str | None = None, strategy_id: str | None = None
) -> bool:
    """True when a device's resource bindings cover the named resource.

    A principal that is not a device is not confined here, and an empty binding list is
    no restriction. A bound device must name the bound resource: an unnamed resource is
    refused rather than assumed shared.
    """
    if device is None or getattr(device, "device_id", None) is None:
        return True
    allowed_orders = device.allowed_order_ids
    allowed_strategies = device.allowed_strategy_ids
    if allowed_orders and (order_id is None or order_id not in allowed_orders):
        return False
    if allowed_strategies and (strategy_id is None or strategy_id not in allowed_strategies):
        return False
    return True


def require_bound(
    device: Principal | None, *, order_id: str | None = None, strategy_id: str | None = None
) -> None:
    if not permits(device, order_id=order_id, strategy_id=strategy_id):
        raise DeviceResourceNotBound("this device is not bound to the resource it named")


def public_device(row: PairedDeviceRow) -> dict[str, Any]:
    """Metadata safe to return. Never the hash or the token."""
    return {
        "id": row.id,
        "label": row.label,
        "scope": row.scope,
        "strategy_ids": list(row.allowed_strategy_ids or []),
        "order_ids": list(row.allowed_order_ids or []),
        "created_at": _iso(row.created_at),
        "last_seen_at": _iso(row.last_seen_at),
        "revoked_at": _iso(row.revoked_at),
    }


def public_code(row: DevicePairingCodeRow, code: str) -> dict[str, Any]:
    """The one-time code and where it points. The code is shown here and never again."""
    return {
        "code": code,
        "expires_at": _iso(row.expires_at),
        "gateway_origin": row.gateway_origin,
        "pairing_uri": pairing_uri(code, row.gateway_origin),
    }


def pairing_uri(code: str, gateway_origin: str) -> str:
    """The QR-able string a device scans: the gateway first, then the one-time code."""
    return f"ezchain://pair?origin={quote(gateway_origin, safe='')}&code={quote(code, safe='')}"


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _iso(value: datetime | None) -> str | None:
    moment = _aware(value)
    return None if moment is None else moment.isoformat()


__all__ = [
    "CODE_PREFIX",
    "DEVICE_SCOPES",
    "DeviceError",
    "DeviceNotFound",
    "DeviceResourceNotBound",
    "DeviceScopeDenied",
    "PAIRING_CODE_TTL_SECONDS",
    "PairingCodeExpired",
    "PairingCodeInvalid",
    "PairingCodeRedeemed",
    "TOKEN_PREFIX",
    "list_devices",
    "mint_code",
    "normalize_scope",
    "pairing_uri",
    "permits",
    "principal",
    "public_code",
    "public_device",
    "redeem",
    "require_bound",
    "revoke_device",
    "verify_token",
]
