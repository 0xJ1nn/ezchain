# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authenticated surface for signing-key rotation and revocation.

Both are Red actions, so both need an ``admin`` principal and both leave a durable audit
line. The route never sees key material: a handle is an opaque id, an owner, a custody
tier, a chain, a public address and a fingerprint. The executor's registry decides the
state machine; this module only checks the caller and maps its refusals to HTTP.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ezchain_core import KeyHandle
from ezchain_executor import (
    IdentityStore,
    IdentityStoreError,
    RotationRecord,
    RotationRefused,
    SigningIdentity,
)

from ..config import Settings, get_settings
from ..deps import get_session
from ..mode import LiveGateRefused
from ..models import KeyRotationAuditRow
from ..ownership import request_principal, require_owned
from ..schemas import (
    IdentityPolicyOut,
    KeyHandleIn,
    KeyRevocationIn,
    KeyRotationAuditOut,
    KeyRotationIn,
    KeyRotationOut,
    LiveReadinessOut,
    LiveSwitchIn,
    LiveSwitchOut,
    ReadinessCheckOut,
    SignerScopeOut,
    SignerStateOut,
    SigningIdentityOut,
)
from ..services import live_execution, live_switch
from ..services.key_rotation import KeyRotationService

router = APIRouter(prefix="/api/v1/vault", tags=["vault"])


def get_key_rotation(request: Request) -> KeyRotationService:
    """The composed rotation service. Absent means this build has no vault surface."""
    service = getattr(request.app.state, "key_rotation", None)
    if not isinstance(service, KeyRotationService):
        raise HTTPException(
            status_code=503,
            detail={"code": "VAULT_UNAVAILABLE", "message": "this build has no vault service"},
        )
    return service


def _principal(request: Request) -> Any:
    principal = request_principal(request)
    if principal is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHORIZED", "message": "a principal is required"},
        )
    return principal


def _is_admin(principal: object) -> bool:
    check = getattr(principal, "has_scope", None)
    return bool(check("admin")) if callable(check) else False


def _handle(value: KeyHandleIn) -> KeyHandle:
    try:
        return KeyHandle(
            handle_id=value.handle_id,
            owner=value.owner,
            custody=value.custody,  # type: ignore[arg-type]
            chain=value.chain,
            address=value.address,
            fingerprint=value.fingerprint,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "HANDLE_INVALID", "message": str(exc)}
        ) from None


def _refusal(exc: RotationRefused) -> HTTPException:
    status = 403 if exc.error == "not_authorized" else 409
    if exc.error == "no_signing_client":
        status = 503
    return HTTPException(
        status_code=status,
        detail={"code": exc.error.upper(), "message": str(exc), "retryable": False},
    )


def _out(record: RotationRecord) -> KeyRotationOut:
    return KeyRotationOut(
        action=record.action,
        owner=record.owner,
        actor=record.actor,
        reason=record.reason,
        recorded_at=record.recorded_at.isoformat(),
        old_handle_id=record.old_handle_id,
        old_fingerprint=record.old_fingerprint,
        new_handle_id=record.new_handle_id,
        new_fingerprint=record.new_fingerprint,
    )


def _audit_out(row: KeyRotationAuditRow) -> KeyRotationAuditOut:
    return KeyRotationAuditOut(
        id=row.id,
        action=row.action,
        owner=row.owner,
        actor=row.actor,
        reason=row.reason,
        recorded_at=row.recorded_at.isoformat(),
        old_handle_id=row.old_handle_id,
        old_fingerprint=row.old_fingerprint,
        new_handle_id=row.new_handle_id,
        new_fingerprint=row.new_fingerprint,
    )


@router.post("/keys/rotate", response_model=KeyRotationOut)
def rotate_key(
    payload: KeyRotationIn,
    request: Request,
    service: KeyRotationService = Depends(get_key_rotation),
) -> KeyRotationOut:
    """Replace the active signing key; the old handle stops signing in the same step."""
    principal = _principal(request)
    require_owned(principal, payload.owner, resource="signing key")
    try:
        record = service.rotate(
            actor=principal.subject,
            admin=_is_admin(principal),
            owner=payload.owner,
            current=_handle(payload.current),
            new=_handle(payload.new),
            reason=payload.reason,
        )
    except RotationRefused as exc:
        raise _refusal(exc) from None
    return _out(record)


@router.post("/keys/revoke", response_model=KeyRotationOut)
def revoke_key(
    payload: KeyRevocationIn,
    request: Request,
    service: KeyRotationService = Depends(get_key_rotation),
) -> KeyRotationOut:
    """Stop the active signing key from signing, with no replacement."""
    principal = _principal(request)
    require_owned(principal, payload.owner, resource="signing key")
    try:
        record = service.revoke(
            actor=principal.subject,
            admin=_is_admin(principal),
            owner=payload.owner,
            current=_handle(payload.current),
            reason=payload.reason,
        )
    except RotationRefused as exc:
        raise _refusal(exc) from None
    return _out(record)


@router.get("/rotation", response_model=list[KeyRotationAuditOut])
def list_rotation(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    service: KeyRotationService = Depends(get_key_rotation),
) -> list[KeyRotationAuditOut]:
    """The durable audit history, newest first. It carries fingerprints, never keys.

    A scoped key reads its own owner's lines only; the deployment token is the operator
    view and reads the workspace history.
    """
    principal = request_principal(request)
    rows = service.audit_lines(limit)
    if principal is not None and not principal.legacy:
        rows = [row for row in rows if row.owner == principal.subject]
    return [_audit_out(row) for row in rows]


def _identity_out(identity: SigningIdentity) -> SigningIdentityOut:
    """Project one stored identity field by field; never a mapping pass-through."""
    handle = identity.handle
    policy = identity.policy
    return SigningIdentityOut(
        handle_id=handle.handle_id,
        owner=handle.owner,
        custody=handle.custody,
        chain=handle.chain,
        address=handle.address,
        fingerprint=handle.fingerprint,
        policy=IdentityPolicyOut(
            label=policy.label,
            chain=policy.chain,
            max_per_trade_usd=str(policy.max_per_trade_usd),
            max_per_day_usd=str(policy.max_per_day_usd),
            token_allowlist=list(policy.token_allowlist),
            enabled=policy.enabled,
        ),
    )


@router.get("/identities", response_model=list[SigningIdentityOut])
def list_identities(request: Request) -> list[SigningIdentityOut]:
    """The caller's signing identities: which public key signs, and under what policy.

    This is a read of public metadata only. The key itself stays behind the vault's
    signer: the route returns a handle id, a custody tier, a public address, a SHA-256
    fingerprint and the policy caps, and has no field a key could travel in.
    """
    principal = _principal(request)
    store = getattr(request.app.state, "identity_store", None)
    if not isinstance(store, IdentityStore):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "VAULT_UNAVAILABLE",
                "message": "this build has no identity store",
            },
        )
    owner = getattr(principal, "owner", None) or principal.subject
    try:
        # The deployment token is the operator view of the workspace, like the rotation
        # history; a person or scoped key sees only the identities it owns.
        identities = store.all() if principal.legacy else store.identities(owner)
    except IdentityStoreError:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "VAULT_UNAVAILABLE",
                "message": "the identity store could not be read",
            },
        ) from None
    return [_identity_out(identity) for identity in identities]


def _checks_out(
    report: live_switch.LiveReadinessReport | live_switch.SwitchDecision,
) -> list[ReadinessCheckOut]:
    return [
        ReadinessCheckOut(
            id=check.id,
            label=check.label,
            ok=check.ok,
            detail=check.detail,
            reason_code=check.reason_code,
        )
        for check in report.checks
    ]


def _readiness_out(report: live_switch.LiveReadinessReport) -> LiveReadinessOut:
    failed = report.failed
    return LiveReadinessOut(
        mode=report.mode,
        ready=report.ready,
        failed_check=failed.id if failed is not None else None,
        checks=_checks_out(report),
        limits=report.limits,
    )


@router.get("/signer", response_model=SignerStateOut)
def signer_state(request: Request, settings: Settings = Depends(get_settings)) -> SignerStateOut:
    """The local signer: locked or not, its public address, and what it may sign alone.

    Only the wallet's owner and the deployment token read it. There is no unlock route: a
    passphrase is typed on the host, never into a browser.
    """
    principal = _principal(request)
    if not principal.legacy and principal.subject != settings.live_signer_owner:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CUSTODY_OWNER_MISMATCH",
                "message": "this signing key belongs to someone else",
            },
        )
    state = live_execution.signer_state(settings)
    return SignerStateOut(
        configured=state.configured,
        reachable=state.reachable,
        unlocked=state.unlocked,
        handle_id=state.handle_id,
        address=state.address,
        fingerprint=state.fingerprint,
        scopes=[SignerScopeOut.model_validate(scope) for scope in state.scopes],
        reason=state.reason,
    )


@router.get("/live-readiness", response_model=LiveReadinessOut)
def live_readiness(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LiveReadinessOut:
    """Every check the live switch reads. A failed check is named, never summarised."""
    return _readiness_out(live_switch.live_readiness(session, settings))


@router.post("/live/switch", response_model=LiveSwitchOut)
def switch_live(
    payload: LiveSwitchIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LiveSwitchOut:
    """Ask to go live or return to paper. Live is granted only when every check passes.

    The route never flips a process setting: the shipped applier can only keep paper,
    because a live start is a deployment change with a signed gate record. The decision
    carries the first failed check so the UI can name it.
    """
    _principal(request)
    service = live_switch.LiveSwitch(
        readiness=lambda: live_switch.live_readiness(session, settings),
        apply=live_switch.no_runtime_switch,
    )
    try:
        decision = service.request(payload.target, acknowledge_risk=payload.acknowledge_risk)
    except LiveGateRefused as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": str(exc)}
        ) from None
    return LiveSwitchOut(
        target=decision.target,
        granted=decision.granted,
        ready=decision.ready,
        mode=decision.mode,
        switched=decision.switched,
        failed_check=decision.failed_check,
        reason_code=decision.reason_code,
        message=decision.message,
        checks=_checks_out(decision),
        limits=decision.limits,
    )
