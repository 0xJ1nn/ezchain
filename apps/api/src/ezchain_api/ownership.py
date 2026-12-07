# SPDX-License-Identifier: AGPL-3.0-or-later
"""Resource-level authorization for scoped keys.

A scope answers "may this key call this method on this route". It does not answer "may this
key touch *this* strategy, bucket, approval or backtest". Without the second question a
``trade`` key can name any id on the deployment, and an ``admin`` key can administer another
principal's keys. This module is the one ownership predicate every id-bearing route calls.

The deployment token (``principal.legacy``) is the operator and owns the workspace. An
absent credential is the self-hosted single-workspace case the rest of the API already
treats as open. Every scoped key, ``admin`` included, is confined to resources whose
recorded owner is its own ``subject``. A resource with no recorded owner is refused for a
scoped key rather than assumed shared: unknown provenance is not permission (CONTRACT I3).
"""

from __future__ import annotations

from typing import Protocol

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from .models import ApiKeyRow, PaperOrderRow, StrategyRow
from .services.api_keys import Principal

RESOURCE_NOT_OWNED = "RESOURCE_NOT_OWNED"


class PrincipalLike(Protocol):
    @property
    def subject(self) -> str: ...

    @property
    def legacy(self) -> bool: ...


def request_principal(request: Request) -> Principal | None:
    """The principal the auth middleware resolved, or ``None`` when auth is open."""
    return getattr(request.state, "principal", None)


def refuse(resource: str) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "code": RESOURCE_NOT_OWNED,
            "message": f"this principal does not own the {resource} it named",
            "retryable": False,
        },
    )


def require_owned(
    principal: PrincipalLike | None,
    owner: str | None,
    *,
    resource: str,
) -> None:
    """Refuse a scoped key naming a resource another principal owns.

    The deployment token and an unauthenticated (auth-disabled) deployment are the
    operator view and pass. A scoped key passes only on an exact subject match; an
    ownerless row is not shared with it.
    """
    if principal is None or principal.legacy:
        return
    if owner is None or owner != principal.subject:
        raise refuse(resource)


def order_owner(session: Session, order: PaperOrderRow) -> str | None:
    """The user an order belongs to, from the attribution recorded when it was placed.

    A person's order names its subject directly. An agent's order is addressed by its key
    id, so the key row supplies the subject; a revoked key row still exists and still
    names its owner, so revocation does not transfer the order. A strategy's order takes
    the strategy creator's owner. An unknown attribution owns nothing.
    """
    if order.actor_kind == "human":
        return order.actor_id
    if order.actor_kind == "agent":
        key = session.get(ApiKeyRow, order.actor_id) if order.actor_id else None
        return None if key is None else key.subject
    if order.actor_kind == "strategy" and order.strategy_id is not None:
        strategy = session.get(StrategyRow, order.strategy_id)
        return None if strategy is None else strategy.created_by_owner
    return None


def strategy_owner(session: Session, strategy_id: str) -> tuple[bool, str | None]:
    """(exists, owner) for one strategy, without raising a not-found."""
    row = session.get(StrategyRow, strategy_id)
    if row is None:
        return False, None
    return True, row.created_by_owner


__all__ = [
    "RESOURCE_NOT_OWNED",
    "PrincipalLike",
    "order_owner",
    "refuse",
    "request_principal",
    "require_owned",
    "strategy_owner",
]
