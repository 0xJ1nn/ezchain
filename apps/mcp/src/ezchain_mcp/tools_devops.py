# SPDX-License-Identifier: AGPL-3.0-or-later
"""The dev-ops surface: launch the local interface, and nothing that touches money.

A dev-ops agent runs in its own MCP process with this surface. It has no order tool, no
ledger read and no strategy tool: the trading surface is a different process with a
different credential, and neither lists the other's tools.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from .tools import Tool, _object

SURFACE = "devops"
SCOPE_DEVOPS = "devops"
DEFAULT_INTERFACE_COMMAND = ("pnpm", "--dir", "apps/web", "dev")
DEFAULT_INTERFACE_URL = "http://127.0.0.1:3000"
COMMAND_ENV = "EZCHAIN_DEVOPS_INTERFACE_COMMAND"


class InterfaceLauncher(Protocol):
    def launch(self) -> dict[str, Any]: ...


class LocalInterfaceLauncher:
    """Start the local interface once and report how to reach it.

    A second launch returns the running process instead of starting another one: the
    interface is one child process per dev-ops server, not a pile of them.
    """

    def __init__(
        self,
        command: Sequence[str] | None = None,
        *,
        url: str = DEFAULT_INTERFACE_URL,
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        configured = os.environ.get(COMMAND_ENV, "").strip()
        self._command = tuple(
            command or (configured.split() if configured else DEFAULT_INTERFACE_COMMAND)
        )
        self._url = url
        self._popen = popen
        self._process: Any = None

    @property
    def running(self) -> bool:
        if self._process is None:
            return False
        poll = getattr(self._process, "poll", None)
        return poll is None or poll() is None

    def launch(self) -> dict[str, Any]:
        if not self.running:
            self._process = self._popen(list(self._command), start_new_session=True)
        return {"pid": self._process.pid, "url": self._url, "command": list(self._command)}


def tools_for(launcher: InterfaceLauncher | None) -> tuple[Tool, ...]:
    """The dev-ops declarations, built around the launcher this process was given."""
    if launcher is None:
        return ()

    def _launch(_client: Any, _arguments: dict[str, Any]) -> Any:
        return launcher.launch()

    return (
        Tool(
            name="ezchain_devops_launch_interface",
            title="Launch the local interface",
            description="Start the local ezCHAIN interface on this machine and return its URL.",
            input_schema=_object({}),
            handler=_launch,
            read_only=False,
            effect="configure",
            scope=SCOPE_DEVOPS,
        ),
    )


TOOLS: tuple[Tool, ...] = ()


__all__ = [
    "COMMAND_ENV",
    "DEFAULT_INTERFACE_COMMAND",
    "DEFAULT_INTERFACE_URL",
    "InterfaceLauncher",
    "LocalInterfaceLauncher",
    "SCOPE_DEVOPS",
    "SURFACE",
    "TOOLS",
    "tools_for",
]
