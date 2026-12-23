# SPDX-License-Identifier: AGPL-3.0-or-later
"""Position protection routes: arm/profile CRUD plus one manual evaluation."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from ezchain_adapters import DexScreenerClient, get_chain
from ezchain_core.ledger import BOOK_LIVE, book_for_mode
from ezchain_core.protection import (
    BUILTIN_PROFILES,
    ProtectionProfile,
    ProtectionValidationError,
)
from ezchain_core.reason_codes import AUTOMATION_CONSENT_REQUIRED

from ..actor import ACTOR_DEVICE, ACTOR_HUMAN, from_principal
from ..composition import require_order_executor
from ..config import Settings, get_settings
from ..deps import get_dexscreener, get_session
from ..models import ProtectionArmRow
from ..schemas import (
    ExitProfileDraftIn,
    ExitProfileDraftOut,
    ExitProfileDraftRejectIn,
    ExitProfilePolicyIn,
    ExitProfilePolicyOut,
    ProtectionArmCancelIn,
    ProtectionArmIn,
    ProtectionArmOut,
    ProtectionArmPatch,
    ProtectionArmSetIn,
    ProtectionArmSetOut,
    ProtectionEffectiveOut,
    ProtectionEvaluateOut,
    ProtectionEventOut,
    ProtectionProfileIn,
    ProtectionProfileOut,
    ProtectionProfilePatch,
)
from ..services import agent_permissions, profile_drafts
from ..services import protection as protection_service
from ..services.protection import (
    ProtectionServiceError,
    arm_to_dict,
    domain_profile_to_dict,
    profile_to_dict,
)

router = APIRouter(prefix="/api/v1/protection", tags=["protection"])


def _expected_version(value: int | None, request: Request) -> int | None:
    """One precondition, two spellings: the body field or an If-Match header.

    A malformed header is a 400, never silently ignored: a caller that thinks
    it sent a precondition must not get an unguarded write.
    """
    if value is not None:
        return value
    header = request.headers.get("if-match")
    if not header:
        return None
    try:
        return int(header.strip().strip('"'))
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_PRECONDITION",
                "message": "If-Match must carry an integer arm version",
                "retryable": False,
            },
        ) from exc


def _known_chain_or_404(value: str | None) -> None:
    """A named chain must exist, top-level or inside a match rule.

    A typo'd ``match.chain`` would silently never match a coin, so it fails
    here with the same 404 the top-level chain gets, naming the chain as sent.
    """
    if value is not None and get_chain(value) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {value}"},
        )


def _match_chain(params: dict[str, Any] | None) -> str | None:
    if not isinstance(params, dict):
        return None
    match = params.get("match")
    if not isinstance(match, dict):
        return None
    chain = match.get("chain")
    return chain if isinstance(chain, str) else None


def _get_or_404(session: Session, arm_id: str) -> ProtectionArmRow:
    row = protection_service.get_arm(session, arm_id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "ARM_NOT_FOUND", "message": "protection arm not found"},
        )
    return row


def _validation_http(exc: ProtectionValidationError) -> HTTPException:
    status = 404 if exc.code in ("PROFILE_NOT_FOUND",) else 422
    return HTTPException(
        status_code=status,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def _gate_configure(request: Request, session: Session, settings: Settings, change: str) -> None:
    """Hold or refuse an agent arming, editing or cancelling protection.

    An arm changes what happens to money after the app closes, so a ``read_only`` agent is
    refused and an ``ask`` agent's write is held for a person. A person's own call passes.
    """
    try:
        agent_permissions.gate_configure(
            session,
            actor=from_principal(getattr(request.state, "principal", None)),
            settings=settings,
            change=change,
        )
    except agent_permissions.ConfigureError as exc:
        raise agent_permissions.configure_http(exc) from exc


def _require_person_for_live(request: Request, book: str) -> None:
    """Only a person sets, changes or cancels an exit that sells real money.

    The exit later sells with nobody watching, so arming it is the approval. An agent that
    could set a stop above the market would hold a live sell order no person agreed to.
    """
    if book != BOOK_LIVE:
        return
    if from_principal(getattr(request.state, "principal", None)).kind != ACTOR_HUMAN:
        raise HTTPException(
            status_code=403,
            detail={
                "code": AUTOMATION_CONSENT_REQUIRED,
                "message": "an exit on the live account needs a person, not an agent key",
                "retryable": False,
            },
        )


@router.get("/arms", response_model=list[ProtectionArmOut])
def list_arms(
    status: str | None = Query(default=None),
    chain: str | None = Query(default=None),
    token_address: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> list[ProtectionArmOut]:
    return [
        ProtectionArmOut.model_validate(arm_to_dict(row))
        for row in protection_service.list_arms(
            session, status=status, chain=chain, token_address=token_address
        )
    ]


@router.post("/arms", response_model=ProtectionArmOut, status_code=201)
def create_arm(
    payload: ProtectionArmIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionArmOut:
    _require_person_for_live(request, book_for_mode(settings.execution_mode))
    _gate_configure(request, session, settings, "protection.arm.create")
    if get_chain(payload.chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {payload.chain}"},
        )
    try:
        row = protection_service.create_arm(
            session,
            chain=payload.chain,
            token_address=payload.token_address,
            token_symbol=payload.token_symbol,
            kind=payload.kind,
            params=payload.params,
            profile_id=payload.profile_id,
            expires_at=payload.expires_at,
            book=book_for_mode(settings.execution_mode),
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    except ProtectionServiceError as exc:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    return ProtectionArmOut.model_validate(arm_to_dict(row))


@router.post("/arms/set", response_model=ProtectionArmSetOut, status_code=201)
def create_arm_set(
    payload: ProtectionArmSetIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionArmSetOut:
    """Store one screen's exit set for one position in one transaction (#870).

    Same auth and configure gate as arming a single exit. Any refused arm
    rolls the whole save back; the screen's previous set is cancelled in the
    same transaction, and exits armed from any other source are left armed
    and reported in ``untouched_arm_ids``. A save whose ``expected_armed``
    baseline is not the armed set now on the position is refused with
    ``PROTECTION_CONFLICT``, and an armed exit of a kind this set would also
    arm is refused with ``ARM_ALREADY_ARMED`` (one stop per position).
    """
    _require_person_for_live(request, book_for_mode(settings.execution_mode))
    _gate_configure(request, session, settings, "protection.arm.create")
    if get_chain(payload.chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {payload.chain}"},
        )
    try:
        created, replaced_ids, untouched_ids = protection_service.create_arm_set(
            session,
            chain=payload.chain,
            token_address=payload.token_address,
            token_symbol=payload.token_symbol,
            source=payload.source,
            profile_id=payload.profile_id,
            expected_armed=[(arm.id, arm.params) for arm in payload.expected_armed],
            arms=[arm.model_dump() for arm in payload.arms],
            book=book_for_mode(settings.execution_mode),
        )
    except ProtectionValidationError as exc:
        session.rollback()
        raise _validation_http(exc) from exc
    except ProtectionServiceError as exc:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    return ProtectionArmSetOut(
        arms=[ProtectionArmOut.model_validate(arm_to_dict(row)) for row in created],
        replaced_arm_ids=replaced_ids,
        untouched_arm_ids=untouched_ids,
    )


@router.get("/arms/{arm_id}", response_model=ProtectionArmOut)
def get_arm(arm_id: str, session: Session = Depends(get_session)) -> ProtectionArmOut:
    return ProtectionArmOut.model_validate(arm_to_dict(_get_or_404(session, arm_id)))


@router.patch("/arms/{arm_id}", response_model=ProtectionArmOut)
def patch_arm(
    arm_id: str,
    payload: ProtectionArmPatch,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionArmOut:
    _require_person_for_live(request, _get_or_404(session, arm_id).book)
    _gate_configure(request, session, settings, "protection.arm.patch")
    expected = _expected_version(payload.expected_version, request)
    try:
        row = protection_service.patch_arm(
            session, arm_id, payload.params, expected_version=expected
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    except ProtectionServiceError as exc:
        status = 404 if exc.code == "ARM_NOT_FOUND" else 409
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    return ProtectionArmOut.model_validate(arm_to_dict(row))


@router.post("/arms/{arm_id}/cancel", response_model=ProtectionArmOut)
def cancel_arm(
    arm_id: str,
    request: Request,
    payload: ProtectionArmCancelIn | None = Body(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionArmOut:
    _require_person_for_live(request, _get_or_404(session, arm_id).book)
    _gate_configure(request, session, settings, "protection.arm.cancel")
    expected = _expected_version(None if payload is None else payload.expected_version, request)
    try:
        row = protection_service.cancel_arm(session, arm_id, expected_version=expected)
    except ProtectionServiceError as exc:
        status = 404 if exc.code == "ARM_NOT_FOUND" else 409
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    return ProtectionArmOut.model_validate(arm_to_dict(row))


@router.post("/arms/{arm_id}/evaluate", response_model=ProtectionEvaluateOut)
async def evaluate_arm(
    arm_id: str,
    request: Request,
    session: Session = Depends(get_session),
    dexscreener: DexScreenerClient = Depends(get_dexscreener),
    settings: Settings = Depends(get_settings),
) -> ProtectionEvaluateOut:
    """One engine tick for one arm, through the same OrderExecutor the loop uses."""
    row = _get_or_404(session, arm_id)
    if row.book != book_for_mode(settings.execution_mode):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "NOT_ARMED",
                "message": f"this exit belongs to the {row.book} account, which is not running",
                "retryable": False,
            },
        )
    executor = require_order_executor(request)
    from ezchain_engine import evaluate_arm_row

    result = await evaluate_arm_row(
        session, row, dexscreener, executor, mode=settings.execution_mode
    )
    session.refresh(row)
    return ProtectionEvaluateOut(
        arm=ProtectionArmOut.model_validate(arm_to_dict(row)),
        action=result.action,
        reason=result.reason,
        sell_fraction=str(result.sell_fraction),
        order_id=result.order_id,
    )


@router.get("/profiles", response_model=list[ProtectionProfileOut])
def list_profiles(
    chain: str | None = Query(default=None), session: Session = Depends(get_session)
) -> list[ProtectionProfileOut]:
    """Built-in smart profiles first, then the person's saved ones, newest first."""
    usage = protection_service.profile_usage(session)
    return [
        ProtectionProfileOut.model_validate(domain_profile_to_dict(profile))
        for profile in BUILTIN_PROFILES
    ] + [
        ProtectionProfileOut.model_validate(profile_to_dict(row, used_by_arms=usage.get(row.id, 0)))
        for row in protection_service.list_profiles(session, chain=chain)
    ]


@router.post("/profiles", response_model=ProtectionProfileOut, status_code=201)
def create_profile(
    payload: ProtectionProfileIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionProfileOut:
    _gate_configure(request, session, settings, "protection.profile.create")
    _known_chain_or_404(payload.chain)
    _known_chain_or_404(_match_chain(payload.params))
    try:
        row = protection_service.create_profile(
            session,
            name=payload.name,
            chain=payload.chain,
            kind=payload.kind,
            params=payload.params,
            rules=payload.rules,
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    return ProtectionProfileOut.model_validate(profile_to_dict(row))


@router.patch("/profiles/{profile_id}", response_model=ProtectionProfileOut)
def patch_profile(
    profile_id: str,
    payload: ProtectionProfilePatch,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionProfileOut:
    # An armed exit reads its profile when its first target fires, so editing the profile
    # edits the exit.
    if protection_service.protects_live(session, profile_id):
        _require_person_for_live(request, BOOK_LIVE)
    _gate_configure(request, session, settings, "protection.profile.patch")
    if "chain" in payload.model_fields_set:
        _known_chain_or_404(payload.chain)
    _known_chain_or_404(_match_chain(payload.params))
    try:
        row = protection_service.update_profile(
            session,
            profile_id,
            name=payload.name,
            chain=payload.chain,
            chain_set="chain" in payload.model_fields_set,
            kind=payload.kind,
            params=payload.params,
            rules=payload.rules,
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    usage = protection_service.profile_usage(session)
    return ProtectionProfileOut.model_validate(
        profile_to_dict(row, used_by_arms=usage.get(row.id, 0))
    )


@router.delete("/profiles/{profile_id}", status_code=204)
def delete_profile(
    profile_id: str,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    _gate_configure(request, session, settings, "protection.profile.delete")
    try:
        protection_service.delete_profile(session, profile_id)
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    except ProtectionServiceError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    return Response(status_code=204)


@router.get("/profiles/effective", response_model=ProtectionEffectiveOut)
def effective_profile(
    chain: str,
    coin_type: str | None = Query(default=None, alias="type"),
    age: str | None = Query(default=None),
    liquidity: str | None = Query(default=None),
    risk: str | None = Query(default=None),
    profile_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> ProtectionEffectiveOut:
    """The profile that applies to one coin, the smart pick beside it, and why.

    The tags are the auto profile's own (``type``, ``age``, ``liquidity``,
    ``risk``); an explicit ``profile_id`` is the person's choice and wins.
    """
    if get_chain(chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"},
        )
    selection = protection_service.select_profile_row(
        session,
        chain,
        coin_type=coin_type,
        age=age,
        liquidity=liquidity,
        risk=risk,
        profile_id=profile_id,
    )
    usage = protection_service.profile_usage(session)

    def out(profile: ProtectionProfile | None) -> ProtectionProfileOut | None:
        if profile is None:
            return None
        return ProtectionProfileOut.model_validate(
            domain_profile_to_dict(profile, used_by_arms=usage.get(profile.id, 0))
        )

    return ProtectionEffectiveOut(
        chain=chain,
        profile=out(selection.profile),
        smart=out(selection.smart),
        source=selection.source,
    )


def _require_person(request: Request, action: str) -> None:
    """A draft decision and the policy behind it belong to the person, never the agent."""
    actor = from_principal(getattr(request.state, "principal", None))
    if actor.kind not in (ACTOR_HUMAN, ACTOR_DEVICE):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "PERMISSION_REQUIRES_PERSON",
                "message": f"a person must {action}",
                "retryable": False,
            },
        )


def _draft_http(exc: profile_drafts.DraftError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


@router.get("/profile-drafts/policy", response_model=ExitProfilePolicyOut)
def get_profile_draft_policy(
    session: Session = Depends(get_session),
) -> ExitProfilePolicyOut:
    """Whether an agent may save a drafted profile without the person, in auto."""
    return ExitProfilePolicyOut(policy=profile_drafts.read_policy(session))


@router.put("/profile-drafts/policy", response_model=ExitProfilePolicyOut)
def put_profile_draft_policy(
    payload: ExitProfilePolicyIn,
    request: Request,
    session: Session = Depends(get_session),
) -> ExitProfilePolicyOut:
    _require_person(request, "change the exit-profile policy")
    actor = from_principal(getattr(request.state, "principal", None))
    policy = profile_drafts.set_policy(
        session, payload.policy, actor_kind=actor.kind, actor_id=actor.id
    )
    return ExitProfilePolicyOut(policy=policy)


@router.post("/profile-drafts", response_model=ExitProfileDraftOut, status_code=201)
def create_profile_draft(
    payload: ExitProfileDraftIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ExitProfileDraftOut:
    """Record an agent's proposed profile; save it only when the mode and policy allow.

    Ask holds the draft for a person, Auto follows the exit-profile policy, and a
    person's own request is always pending until they approve it. The draft arms
    nothing: only an approve (or an allowed auto save) creates the profile row.
    """
    actor = from_principal(getattr(request.state, "principal", None))
    automation = agent_permissions.requires_automation_gate(actor)
    source = "agent" if automation else "person"
    try:
        agent_permissions.gate_configure(
            session, actor=actor, settings=settings, change="protection.profile_draft.create"
        )
    except agent_permissions.ConfigureError as exc:
        # A held configure is exactly a pending draft; every other refusal stands.
        if exc.code != "PERMISSION_ASK":
            raise agent_permissions.configure_http(exc) from exc
    mode = (
        agent_permissions.mode_for(session, actor.principal or settings.workspace_id, settings)
        if automation
        else None
    )
    save_now = profile_drafts.should_save_now(mode=mode, policy=profile_drafts.read_policy(session))
    try:
        row = profile_drafts.create_draft(
            session,
            request=payload.request,
            payload={
                "name": payload.name,
                "chain": payload.chain,
                "kind": payload.kind,
                "params": payload.params,
                "rules": payload.rules,
            },
            source=source,
            save_now=save_now,
            decided_by_kind=actor.kind if save_now else None,
            decided_by_id=actor.id if save_now else None,
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    except profile_drafts.DraftError as exc:
        raise _draft_http(exc) from exc
    return ExitProfileDraftOut.model_validate(profile_drafts.draft_to_dict(row))


@router.get("/profile-drafts", response_model=list[ExitProfileDraftOut])
def list_profile_drafts(
    status: str | None = Query(default=None), session: Session = Depends(get_session)
) -> list[ExitProfileDraftOut]:
    return [
        ExitProfileDraftOut.model_validate(profile_drafts.draft_to_dict(row))
        for row in profile_drafts.list_drafts(session, status=status)
    ]


@router.get("/profile-drafts/{draft_id}", response_model=ExitProfileDraftOut)
def get_profile_draft(
    draft_id: str, session: Session = Depends(get_session)
) -> ExitProfileDraftOut:
    row = profile_drafts.get_draft(session, draft_id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "PROFILE_DRAFT_NOT_FOUND", "message": "unknown profile draft"},
        )
    return ExitProfileDraftOut.model_validate(profile_drafts.draft_to_dict(row))


@router.post("/profile-drafts/{draft_id}/approve", response_model=ExitProfileDraftOut)
def approve_profile_draft(
    draft_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> ExitProfileDraftOut:
    _require_person(request, "approve an exit-profile draft")
    actor = from_principal(getattr(request.state, "principal", None))
    try:
        row = profile_drafts.approve_draft(
            session, draft_id, actor_kind=actor.kind, actor_id=actor.id
        )
    except ProtectionValidationError as exc:
        # A stored canonical payload revalidated under newer rules is a refused
        # save (422), never a 500.
        raise _validation_http(exc) from exc
    except profile_drafts.DraftError as exc:
        raise _draft_http(exc) from exc
    return ExitProfileDraftOut.model_validate(profile_drafts.draft_to_dict(row))


@router.post("/profile-drafts/{draft_id}/reject", response_model=ExitProfileDraftOut)
def reject_profile_draft(
    draft_id: str,
    request: Request,
    payload: ExitProfileDraftRejectIn | None = Body(default=None),
    session: Session = Depends(get_session),
) -> ExitProfileDraftOut:
    _require_person(request, "reject an exit-profile draft")
    actor = from_principal(getattr(request.state, "principal", None))
    try:
        row = profile_drafts.reject_draft(
            session,
            draft_id,
            reason=None if payload is None else payload.reason,
            actor_kind=actor.kind,
            actor_id=actor.id,
        )
    except profile_drafts.DraftError as exc:
        raise _draft_http(exc) from exc
    return ExitProfileDraftOut.model_validate(profile_drafts.draft_to_dict(row))


def _arm_events(arm_id: str, session: Session, limit: int) -> list[ProtectionEventOut]:
    _get_or_404(session, arm_id)
    return [
        ProtectionEventOut.model_validate(protection_service.event_to_dict(row))
        for row in protection_service.list_events(session, arm_id, limit=limit)
    ]


@router.get("/arms/{arm_id}/events", response_model=list[ProtectionEventOut])
def arm_events(
    arm_id: str,
    limit: int = Query(default=200, ge=1, le=500),
    session: Session = Depends(get_session),
) -> list[ProtectionEventOut]:
    """Newest first. The trail is read-only; there is no event mutation route."""
    return _arm_events(arm_id, session, limit)
