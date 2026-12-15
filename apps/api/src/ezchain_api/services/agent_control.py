# SPDX-License-Identifier: AGPL-3.0-or-later
"""The operator's agent control plane, persisted so every session process reads it.

The runtime stops a session before its next model turn or tool call when the
:class:`~ezchain_agent_runtime.KillSwitch` it holds is armed; the control plane is the
operator-owned side of that signal. Keeping it in ``system_flags`` instead of process
memory is what makes it reach *every* running session: a session process reads the row at
each gate, so an arm from the API applies to a session in another process and survives a
restart.

The switch is operator-only. An agent key is a credential the agent itself holds, so even
an ``admin``-scoped one is refused at the route: arming is not a capability an agent can
be given.
"""

from __future__ import annotations

from collections.abc import Iterator, MutableMapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ezchain_agent_runtime import ControlPlane, KillSwitch, Operator

from ..db import session_factory
from ..models import SystemFlagRow

CONTROL_PLANE_KEY = "agent_control_plane"
# With no credential configured there is no authenticated subject; a development
# process still arms the switch, and the trace says which identity that was.
UNATTRIBUTED_OPERATOR = "operator"


class ControlPlaneFlagStore(MutableMapping[str, object]):
    """A mapping over the persisted control-plane flag.

    Reads force a SELECT (``populate_existing``) so a session that read the flag once
    still sees an arm from another process at its next gate; a cached row would keep a
    stopped desk running. Writes persist the whole payload after each change.
    """

    def __init__(self, session: Session, key: str = CONTROL_PLANE_KEY) -> None:
        self._session = session
        self._key = key

    def _row(self) -> SystemFlagRow | None:
        return self._session.get(SystemFlagRow, self._key, populate_existing=True)

    def _payload(self) -> dict[str, object]:
        row = self._row()
        return {} if row is None else dict(row.value or {})

    def _write(self, payload: dict[str, object]) -> None:
        row = self._row()
        if row is None:
            row = SystemFlagRow(key=self._key, value={})
            self._session.add(row)
        row.value = payload
        self._session.commit()
        self._session.refresh(row)

    def replace(self, payload: dict[str, object]) -> None:
        """Persist the whole signal in one transaction.

        One UPDATE (or one INSERT) is a single statement: an arm and a release
        race for the last commit, but neither can observe or leave a half-written
        payload, so the stored row is never armed without the operator that armed
        it. A release that commits after an arm leaves the switch released; a
        release that commits before it is overwritten by the arm.
        """
        value = dict(payload)
        written = self._session.execute(
            update(SystemFlagRow).where(SystemFlagRow.key == self._key).values(value=value)
        )
        updated = cast(CursorResult[Any], written).rowcount
        if not updated:
            try:
                with self._session.begin_nested():
                    self._session.add(SystemFlagRow(key=self._key, value=value))
            except IntegrityError:
                # Another process inserted the row first; this payload still has to
                # land as one statement rather than be lost.
                self._session.execute(
                    update(SystemFlagRow).where(SystemFlagRow.key == self._key).values(value=value)
                )
        self._session.commit()

    def __getitem__(self, item: str) -> object:
        payload = self._payload()
        if item not in payload:
            raise KeyError(item)
        return payload[item]

    def __setitem__(self, item: str, value: object) -> None:
        payload = self._payload()
        payload[item] = value
        self._write(payload)

    def __delitem__(self, item: str) -> None:
        payload = self._payload()
        del payload[item]
        self._write(payload)

    def __iter__(self) -> Iterator[str]:
        return iter(self._payload())

    def __len__(self) -> int:
        return len(self._payload())

    @property
    def updated_at(self) -> datetime | None:
        row = self._row()
        return None if row is None else row.updated_at


@dataclass(frozen=True)
class AgentControl:
    """The current signal, in the shape the operator surface reports it."""

    armed: bool
    reason: str | None
    armed_by: str | None
    updated_at: datetime | None

    def to_dict(self) -> dict[str, Any]:
        stamp = None
        if self.updated_at is not None:
            stamp = (
                self.updated_at.astimezone(UTC)
                if self.updated_at.tzinfo is not None
                else self.updated_at.replace(tzinfo=UTC)
            ).isoformat()
        return {
            "armed": self.armed,
            "reason": self.reason,
            "armed_by": self.armed_by,
            "updated_at": stamp,
        }


def control_plane(session: Session) -> ControlPlane:
    """The one control plane the operator writes and a session reads, over the flag."""
    return ControlPlane(ControlPlaneFlagStore(session))


def session_kill_switch() -> KillSwitch:
    """The read-only switch a running session holds over the persisted flag.

    ``ezchain-harness --control-plane ezchain_api.services.agent_control:session_kill_switch``
    builds it inside the session process, so the loop re-reads the operator's row before
    every model turn and tool call instead of trusting process memory.
    """
    return control_plane(session_factory()()).reader()


def read_agent_control(session: Session) -> AgentControl:
    """The persisted signal; an absent row is the released default, never a write."""
    store = ControlPlaneFlagStore(session)
    control = ControlPlane(store)
    return AgentControl(
        armed=control.armed,
        reason=control.reason or None,
        armed_by=control.armed_by,
        updated_at=store.updated_at,
    )


def set_agent_control(
    session: Session, *, operator: str, active: bool, reason: str | None = None
) -> AgentControl:
    """Arm or release the signal for every running session, recording who did it."""
    control = control_plane(session)
    person = Operator(operator)
    if active:
        control.arm(person, reason or "")
    else:
        control.release(person)
    return read_agent_control(session)


__all__ = [
    "CONTROL_PLANE_KEY",
    "UNATTRIBUTED_OPERATOR",
    "AgentControl",
    "ControlPlaneFlagStore",
    "control_plane",
    "read_agent_control",
    "session_kill_switch",
    "set_agent_control",
]
