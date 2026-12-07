# SPDX-License-Identifier: AGPL-3.0-or-later
"""The operator's control-plane switch: one signal every running session arms from.

An operator arms it once and every session reads it before its next model turn and its
next tool call. The store is injected (a mapping the deployment persists), so a restarted
process reads the same signal; the default is process memory for one process's sessions.
Only an :class:`Operator` may arm or release it - an agent credential is refused, and the
trace records the operator's subject on the observation that stopped the session.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from dataclasses import dataclass

from .killswitch import KillSwitch

ARMED_KEY = "armed"
REASON_KEY = "reason"
ARMED_BY_KEY = "armed_by"


class ControlPlaneRefused(PermissionError):
    """A principal that is not the operator tried to arm or release the switch."""


@dataclass(frozen=True)
class Operator:
    """The person operating the deployment. The only principal that may arm the switch."""

    subject: str
    role: str = "operator"

    def __post_init__(self) -> None:
        if not self.subject:
            raise ValueError("an operator needs a subject")
        if self.role != "operator":
            raise ControlPlaneRefused(f"role {self.role!r} is not the operator")


@dataclass(frozen=True)
class AgentCredential:
    """An agent key, named so the refusal is testable. It never arms the switch."""

    key_id: str


class ControlPlane:
    """The operator-owned switch every running session reads.

    ``store`` is where the signal lives: process memory by default, or a mapping the
    deployment persists (a database row adapter) so arming survives a restart and reaches
    every process. The values are plain strings and a bool, never a credential.
    """

    def __init__(self, store: MutableMapping[str, object] | None = None) -> None:
        self._store: MutableMapping[str, object] = {} if store is None else store

    @property
    def armed(self) -> bool:
        return bool(self._store.get(ARMED_KEY, False))

    @property
    def reason(self) -> str:
        value = self._store.get(REASON_KEY, "")
        return value if isinstance(value, str) else ""

    @property
    def armed_by(self) -> str | None:
        value = self._store.get(ARMED_BY_KEY)
        return value if isinstance(value, str) and value else None

    def arm(self, operator: object, reason: str = "") -> None:
        if not isinstance(operator, Operator):
            raise ControlPlaneRefused("only the operator may arm the control-plane switch")
        # Attribute first, then arm. A persisted store writes one key per step, so a
        # session reading between the writes must never see armed=true without the
        # operator the trace is supposed to name.
        self._store[REASON_KEY] = reason
        self._store[ARMED_BY_KEY] = operator.subject
        self._store[ARMED_KEY] = True

    def release(self, operator: object) -> None:
        if not isinstance(operator, Operator):
            raise ControlPlaneRefused("only the operator may release the control-plane switch")
        self._store[ARMED_KEY] = False
        self._store[REASON_KEY] = ""
        self._store.pop(ARMED_BY_KEY, None)

    def reader(self) -> KillSwitch:
        """The read-only view a session holds: it can observe, never change, the signal."""
        return _ControlPlaneReader(self)


class _ControlPlaneReader:
    """One session's read-only view of the control plane."""

    def __init__(self, control: ControlPlane) -> None:
        self._control = control

    @property
    def armed(self) -> bool:
        return self._control.armed

    @property
    def reason(self) -> str:
        return self._control.reason

    @property
    def armed_by(self) -> str | None:
        return self._control.armed_by


__all__ = [
    "AgentCredential",
    "ControlPlane",
    "ControlPlaneRefused",
    "Operator",
]
