# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unattended orders must stay inside the user's session-key scope.

A person in the loop signs with their own wallet and may pass their own warnings. An agent
or a strategy has no wallet prompt: its order may only be signed by a session key whose
scope the user set, and anything outside that scope refuses before the venue sees it. The
guard reads the key on every order, so revocation and expiry take effect on the next run.

The order kind comes from the intent the pipeline already priced: ``automation`` means a
rule ran without a prompt and ``strategy_id`` means the engine placed it. Neither is a
request field a caller can set to bypass the check; both are server-side attribution.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from ezchain_core import (
    CUSTODY_OWNER_MISMATCH,
    VAULT_UNKNOWN_HANDLE,
    ApprovedIntent,
    Intent,
    Order,
    VaultRefused,
)
from ezchain_core.vault import SessionKey

from .vault import SessionKeyVault


@runtime_checkable
class SessionHandleResolver(Protocol):
    """Resolve the session-key handle an unattended intent is allowed to use.

    Injected by the deployment: a handle is a server-side fact bound to the automation
    rule or agent key, not a value a request may supply. ``None`` means no key was scoped
    for this run, which is a refusal rather than an unscoped signature.
    """

    def for_intent(self, intent: Intent) -> str | None: ...


class OrderScopeRefused(RuntimeError):
    """The order is not the one that was approved. ``code`` is a registered reason."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


@runtime_checkable
class OrderScope(Protocol):
    """The last check on a priced order before anything is built or signed.

    :class:`SessionScopeGuard` is the in-process form. A deployment whose signer runs in
    its own process keeps the scope there and passes a check that records who approved.
    """

    def check(
        self, intent: Intent, order: Order, *, notional_usd: Decimal, now: datetime
    ) -> object | None: ...


@dataclass(frozen=True)
class SessionScopeGuard:
    """The pre-sign check for agent and strategy orders.

    ``cluster``, ``recipient`` and ``program_id`` are the executor's own custody facts, the
    same ones a signing boundary uses to bind the transaction. They are construction state
    here so the guard can build the exact approval the scope compares against, independent
    of whether this pipeline signs in paper or in live.
    """

    vault: SessionKeyVault
    handles: SessionHandleResolver
    cluster: str
    recipient: str
    program_id: str

    @staticmethod
    def requires_scope(intent: Intent) -> bool:
        """True when no person will be asked to approve this order."""
        return intent.automation is not None or intent.strategy_id is not None

    def check(
        self,
        intent: Intent,
        order: Order,
        *,
        notional_usd: Decimal,
        now: datetime,
    ) -> SessionKey | None:
        """The authorized key for an unattended order, or ``None`` for a human order.

        Any refusal carries a reason code from the one taxonomy, so the pipeline can record
        it as a normal pre-submit denial instead of a crash.
        """
        if not self.requires_scope(intent):
            return None
        owner = order.actor or intent.actor
        if not owner:
            raise VaultRefused(CUSTODY_OWNER_MISMATCH, "an unattended order has no owner")
        handle_id = self.handles.for_intent(intent)
        if not handle_id:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "this automation has no session key")
        approved = ApprovedIntent.from_order(
            order,
            cluster=self.cluster,
            recipient=self.recipient,
            program_id=self.program_id,
        )
        return self.vault.reserve(
            handle_id=handle_id,
            owner=owner,
            approved=approved,
            notional_usd=notional_usd,
            now=now,
        )


__all__ = ["OrderScope", "OrderScopeRefused", "SessionHandleResolver", "SessionScopeGuard"]
