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
from typing import Protocol

from .killswitch import KillSwitch

ARMED_KEY = "armed"
REASON_KEY = "reason"
ARMED_BY_KEY = "armed_by"


class AtomicReplace(Protocol):
    """A store that can persist a whole payload in one step.

    A mapping writes one key at a time; a persisted store that also implements this
    method commits every key in one transaction, so two operators racing cannot
    interleave inside one arm or release.
    """

    def replace(self, payload: dict[str, object]) -> None: ...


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

    def _commit(self, payload: dict[str, object]) -> None:
        """Persist one whole signal: never a single key of an arm or a release.

        A store with :meth:`AtomicReplace.replace` (the persisted control plane)
        commits the payload in one transaction, so a concurrent release lands
        before or after the arm, never between its keys. A plain mapping has no
        transaction to split; its contents are replaced as one payload too.
        """
        replace = getattr(self._store, "replace", None)
        if callable(replace):
            replace(payload)
            return
        self._store.update(payload)
        for key in [key for key in self._store if key not in payload]:
            del self._store[key]

    def arm(self, operator: object, reason: str = "") -> None:
        if not isinstance(operator, Operator):
            raise ControlPlaneRefused("only the operator may arm the control-plane switch")
        self._commit({REASON_KEY: reason, ARMED_BY_KEY: operator.subject, ARMED_KEY: True})

    def release(self, operator: object) -> None:
        if not isinstance(operator, Operator):
            raise ControlPlaneRefused("only the operator may release the control-plane switch")
        self._commit({ARMED_KEY: False, REASON_KEY: ""})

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
    "AtomicReplace",
    "ControlPlane",
    "ControlPlaneRefused",
    "Operator",
]
