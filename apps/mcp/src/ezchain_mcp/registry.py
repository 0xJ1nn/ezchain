# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tool registry: one declaration per tool, discovered by module.

A domain adds tools by dropping a ``tools_<domain>.py`` module into this package that
exports a ``TOOLS`` tuple (or a ``tools_for`` factory when it needs an injected object)
and declares its ``SURFACE``. The server never keeps a hand-maintained list of domains,
so a new field can ship its own tools without editing this file or the core tool table.

Two surfaces exist and never share a process: ``trading`` talks to the API with a scoped
agent key, ``devops`` launches the local interface and has no money tool at all.

The registry is the single place that decides which declarations form a surface. It refuses
duplicate names: two modules claiming one name is a wiring error, not a tool the model may
call with an ambiguous handler.
"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

from . import tools as _core
from .tools import Tool
from .tools_devops import InterfaceLauncher

_SEARCH_PATH = [str(Path(__file__).resolve().parent)]

SURFACES = ("trading", "devops")


def _module_names() -> tuple[str, ...]:
    """The short names of every ``tools_*.py`` module in this package."""
    return tuple(
        name
        for _, name, is_package in pkgutil.iter_modules(_SEARCH_PATH)
        if name.startswith("tools_") and not is_package
    )


def discovered_tools(
    *,
    surface: str = "trading",
    launcher: InterfaceLauncher | None = None,
) -> tuple[Tool, ...]:
    """Every tool declared by a discovered domain module of one surface, in module order."""
    if surface not in SURFACES:
        raise ValueError(f"unknown MCP surface {surface!r}")
    found: list[Tool] = []
    for name in _module_names():
        module = importlib.import_module(f"{__package__}.{name}")
        if getattr(module, "SURFACE", "trading") != surface:
            continue
        factory = getattr(module, "tools_for", None)
        if factory is not None:
            found.extend(factory(launcher))
        else:
            found.extend(getattr(module, "TOOLS", ()))
    return tuple(found)


def all_tools(
    *,
    allow_writes: bool,
    surface: str = "trading",
    launcher: InterfaceLauncher | None = None,
) -> tuple[Tool, ...]:
    """The full surface: core tools plus the discovered domain tools of that surface."""
    if surface not in SURFACES:
        raise ValueError(f"unknown MCP surface {surface!r}")
    if surface == "devops":
        # No core tool is a dev-ops tool: this surface is exactly its own declarations.
        return discovered_tools(surface="devops", launcher=launcher)
    discovered = discovered_tools()
    declarations = _core.READ_TOOLS + tuple(tool for tool in discovered if tool.read_only)
    if allow_writes:
        declarations = (
            declarations
            + _core.WRITE_TOOLS
            + tuple(tool for tool in discovered if not tool.read_only)
        )
    names = [tool.name for tool in declarations]
    if len(set(names)) != len(names):
        duplicates = sorted({name for name in names if names.count(name) > 1})
        raise ValueError(f"duplicate MCP tool declarations: {duplicates}")
    return declarations


def tool_by_name(
    *,
    allow_writes: bool,
    surface: str = "trading",
    launcher: InterfaceLauncher | None = None,
) -> dict[str, Tool]:
    return {
        tool.name: tool
        for tool in all_tools(allow_writes=allow_writes, surface=surface, launcher=launcher)
    }


def write_tool_names(*, surface: str = "trading") -> frozenset[str]:
    """Every declaration that mutates, including those from discovered modules.

    The server uses this to refuse a write by name even when the surface is read-only, so a
    hidden write answers ``WRITES_DISABLED`` rather than pretending the tool does not exist.
    The dev-ops surface has no hidden API write: its one tool is the launch it exists for.
    """
    if surface not in SURFACES:
        raise ValueError(f"unknown MCP surface {surface!r}")
    if surface == "devops":
        return frozenset()
    return frozenset(
        tool.name for tool in _core.WRITE_TOOLS + discovered_tools() if tool.effect != "read"
    )


__all__ = [
    "SURFACES",
    "all_tools",
    "discovered_tools",
    "tool_by_name",
    "write_tool_names",
]
