# SPDX-License-Identifier: AGPL-3.0-or-later
"""The runtime's own kill switch.

Arming it is an operator act, not an agent tool. The loop reads :attr:`KillSwitch.armed`
before every model turn and before every tool call, so an armed switch stops a running
session at the next step — within one tool call. :attr:`KillSwitch.armed_by` names the
operator that armed it, so the trace says who stopped the session.
"""

from __future__ import annotations

from typing import Protocol


class KillSwitch(Protocol):
    @property
    def armed(self) -> bool: ...

    @property
    def reason(self) -> str: ...

    @property
    def armed_by(self) -> str | None: ...


class InMemoryKillSwitch:
    def __init__(
        self, *, armed: bool = False, reason: str = "", armed_by: str | None = None
    ) -> None:
        self._armed = armed
        self._reason = reason
        self._armed_by = armed_by if armed else None

    @property
    def armed(self) -> bool:
        return self._armed

    @property
    def reason(self) -> str:
        return self._reason

    @property
    def armed_by(self) -> str | None:
        return self._armed_by

    def arm(self, reason: str = "", *, armed_by: str | None = None) -> None:
        self._armed = True
        self._reason = reason
        self._armed_by = armed_by

    def release(self) -> None:
        self._armed = False
        self._reason = ""
        self._armed_by = None


__all__ = ["InMemoryKillSwitch", "KillSwitch"]
