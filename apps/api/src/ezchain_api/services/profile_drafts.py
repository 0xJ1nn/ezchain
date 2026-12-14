# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exit profile drafts: an agent's proposal, the policy, and the person's decision.

A draft is not a profile. It stores the validated request and exactly one decision, and
the profile row is created only when the person approves it or when the agent's mode and
the exit-profile policy both allow the save. The decision is written once: a second
approve or reject sees a non-pending row and is refused, never replayed.
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from ezchain_adapters import get_chain
from ezchain_core.protection import validate_profile_full
from ezchain_core.types import utcnow as core_now

from ..models import ExitProfileDraftRow, SystemFlagRow
from . import protection as protection_service

Policy = Literal["ask", "allow"]
DraftStatus = Literal["pending", "saved", "approved", "rejected"]

POLICY_KEY = "agent_exit_profile_policy"
POLICIES: tuple[Policy, ...] = ("ask", "allow")
DRAFT_STATUSES: tuple[DraftStatus, ...] = ("pending", "saved", "approved", "rejected")


def should_save_now(*, mode: str | None, policy: Policy) -> bool:
    """Auto (or a future Bypass) saves a draft only when the policy allows it.

    A person's request has no mode and always waits for their own approval.
    """
    return mode in ("auto", "bypass") and policy == "allow"


class DraftError(ValueError):
    """A typed refusal on the draft lifecycle."""

    def __init__(self, code: str, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def read_policy(session: Session) -> Policy:
    row = session.get(SystemFlagRow, POLICY_KEY, populate_existing=True)
    value = (row.value or {}).get("policy") if row is not None else None
    return "allow" if value == "allow" else "ask"


def set_policy(session: Session, policy: str, *, actor_kind: str, actor_id: str | None) -> Policy:
    if policy not in POLICIES:
        raise DraftError("PROFILE_DRAFT_POLICY_INVALID", "policy must be ask or allow", 422)
    stamp = core_now()
    row = session.get(SystemFlagRow, POLICY_KEY)
    if row is None:
        row = SystemFlagRow(key=POLICY_KEY, value={}, updated_at=stamp)
        session.add(row)
    row.value = {
        "policy": policy,
        "updated_by_kind": actor_kind,
        "updated_by_id": actor_id,
    }
    row.updated_at = stamp
    session.commit()
    session.refresh(row)
    return policy


def _canonical(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate the whole request once, and store the canonical form the card shows."""
    settings = validate_profile_full(
        payload.get("name", ""),
        payload.get("chain"),
        payload.get("kind", "smart"),
        payload.get("params") or {},
        payload.get("rules") or [],
    )
    return {
        "name": str(payload.get("name", "")).strip(),
        "chain": payload.get("chain"),
        "kind": payload.get("kind", "smart"),
        "params": settings.params(),
        "rules": list(settings.rules),
    }


def draft_to_dict(row: ExitProfileDraftRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "request": row.request,
        "payload": row.payload or {},
        "status": row.status,
        "source": row.source,
        "profile_id": row.profile_id,
        "decided_by_kind": row.decided_by_kind,
        "decided_by_id": row.decided_by_id,
        "decided_at": None if row.decided_at is None else row.decided_at.isoformat(),
        "reason": row.reason,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
        "mode": "paper",
    }


def get_draft(session: Session, draft_id: str) -> ExitProfileDraftRow | None:
    return session.get(ExitProfileDraftRow, draft_id)


def list_drafts(session: Session, *, status: str | None = None) -> list[ExitProfileDraftRow]:
    query = select(ExitProfileDraftRow).order_by(ExitProfileDraftRow.created_at.desc())
    if status is not None:
        query = query.where(ExitProfileDraftRow.status == status)
    return list(session.scalars(query).all())


def create_draft(
    session: Session,
    *,
    request: str,
    payload: dict[str, Any],
    source: str,
    save_now: bool,
    decided_by_kind: str | None = None,
    decided_by_id: str | None = None,
) -> ExitProfileDraftRow:
    """Record the proposal and, when allowed, the profile it would have created."""
    if not request.strip() or len(request) > 500:
        raise DraftError("PROFILE_DRAFT_REQUEST_INVALID", "request is required (1-500 chars)", 422)
    # The approve path creates the profile straight from this payload, bypassing
    # the create route's chain check; validate every named chain now, at record
    # time, so an unknown chain can never be stored and approved into a profile
    # that matches nothing.
    match = (payload.get("params") or {}).get("match") or {}
    for chain in (payload.get("chain"), match.get("chain") if isinstance(match, dict) else None):
        if chain is not None and get_chain(chain) is None:
            raise DraftError("PROFILE_DRAFT_REQUEST_INVALID", f"unknown chain {chain}", 422)
    canonical = _canonical(payload)
    row = ExitProfileDraftRow(
        request=request.strip(),
        payload=canonical,
        status="pending",
        source=source,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    if save_now:
        _save(session, row, decision="saved", actor_kind=decided_by_kind, actor_id=decided_by_id)
    return row


def _save(
    session: Session,
    row: ExitProfileDraftRow,
    *,
    decision: Literal["saved", "approved"],
    actor_kind: str | None,
    actor_id: str | None,
) -> ExitProfileDraftRow:
    """Claim the pending row, then create the profile in the same transaction."""
    payload = dict(row.payload or {})
    claim = session.execute(
        update(ExitProfileDraftRow)
        .where(ExitProfileDraftRow.id == row.id, ExitProfileDraftRow.status == "pending")
        .values(
            status=decision,
            decided_by_kind=actor_kind,
            decided_by_id=actor_id,
            decided_at=core_now(),
        )
    )
    claimed = isinstance(claim, CursorResult) and claim.rowcount == 1
    if not claimed:
        session.rollback()
        raise DraftError("PROFILE_DRAFT_NOT_PENDING", "this draft was already decided")
    profile = protection_service.create_profile(
        session,
        name=payload["name"],
        chain=payload.get("chain"),
        kind=payload.get("kind", "smart"),
        params=payload.get("params") or {},
        rules=payload.get("rules") or [],
        commit=False,
    )
    session.execute(
        update(ExitProfileDraftRow)
        .where(ExitProfileDraftRow.id == row.id)
        .values(profile_id=profile.id)
    )
    session.commit()
    session.refresh(row)
    return row


def approve_draft(
    session: Session,
    draft_id: str,
    *,
    actor_kind: str | None,
    actor_id: str | None,
) -> ExitProfileDraftRow:
    row = get_draft(session, draft_id)
    if row is None:
        raise DraftError("PROFILE_DRAFT_NOT_FOUND", "unknown profile draft", 404)
    if row.status != "pending":
        raise DraftError("PROFILE_DRAFT_NOT_PENDING", "this draft was already decided")
    return _save(session, row, decision="approved", actor_kind=actor_kind, actor_id=actor_id)


def reject_draft(
    session: Session,
    draft_id: str,
    *,
    reason: str | None,
    actor_kind: str | None,
    actor_id: str | None,
) -> ExitProfileDraftRow:
    row = get_draft(session, draft_id)
    if row is None:
        raise DraftError("PROFILE_DRAFT_NOT_FOUND", "unknown profile draft", 404)
    claim = session.execute(
        update(ExitProfileDraftRow)
        .where(ExitProfileDraftRow.id == draft_id, ExitProfileDraftRow.status == "pending")
        .values(
            status="rejected",
            reason=reason,
            decided_by_kind=actor_kind,
            decided_by_id=actor_id,
            decided_at=core_now(),
        )
    )
    if not isinstance(claim, CursorResult) or claim.rowcount != 1:
        session.rollback()
        raise DraftError("PROFILE_DRAFT_NOT_PENDING", "this draft was already decided")
    session.commit()
    session.refresh(row)
    return row


__all__ = [
    "DraftError",
    "POLICIES",
    "POLICY_KEY",
    "approve_draft",
    "create_draft",
    "draft_to_dict",
    "get_draft",
    "list_drafts",
    "read_policy",
    "should_save_now",
    "reject_draft",
    "set_policy",
]
