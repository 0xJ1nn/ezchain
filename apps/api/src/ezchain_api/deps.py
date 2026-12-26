# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI dependencies."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any, cast

from fastapi import Depends, Request
from fastapi.requests import HTTPConnection
from sqlalchemy.orm import Session

from ezchain_adapters import DexScreenerClient, GeckoTerminalClient, QuoteRouter
from ezchain_adapters.safety import TokenSafetyChecker
from ezchain_engine import PluginHost, PluginRegistry

from .config import Settings, get_settings
from .db import REQUEST_SESSIONS, session_factory
from .offload import RequestSlot
from .services.market_browse import MarketBrowse
from .services.market_monitor import MarketMonitor
from .services.provider_secrets import (
    SecretCipher,
    build_secret_cipher,
    forget_stored_secret,
)


async def get_session(connection: HTTPConnection) -> AsyncIterator[Session]:
    """One session per request. A burst queues here, on the event loop.

    A request that holds a pooled connection still needs a worker thread to go on: to run
    its next query, or to write its reply. Without this gate a burst left every thread
    waiting for a connection and every connection waiting for a thread, so nothing moved
    until the pool timed out and the requests failed.
    """
    state = connection.app.state
    slots: asyncio.Semaphore | None = getattr(state, "request_sessions", None)
    if slots is None:
        slots = state.request_sessions = asyncio.Semaphore(REQUEST_SESSIONS)
    slot = RequestSlot(slots)
    await slot.acquire()
    try:
        with session_factory()() as session:
            slot.attach(session)
            yield session
    finally:
        slot.release()


def get_session_factory() -> Callable[[], Session]:
    """A factory for work that outlives the request, such as a pending order."""
    return session_factory()


# Tasks started after a response left the handler; a dropped reference lets the loop
# collect a running task, which would strand a pending order.
_BACKGROUND: set[asyncio.Task[Any]] = set()


def get_order_scheduler() -> Callable[[Coroutine[Any, Any, None]], object]:
    """Schedule a pending order's completion on the running loop."""

    def schedule(coro: Coroutine[Any, Any, None]) -> object:
        task = asyncio.create_task(coro)
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)
        return task

    return schedule


def get_secret_cipher(settings: Settings = Depends(get_settings)) -> SecretCipher:
    """The configured provider-key store. Availability is checked on creation."""
    return build_secret_cipher(settings)


def get_secret_forgetter(
    settings: Settings = Depends(get_settings),
) -> Callable[[str], None]:
    """Delete a stored key through the backend named by its prefix."""

    def forget(stored: str) -> None:
        forget_stored_secret(stored, settings)

    return forget


def get_dexscreener(request: Request) -> DexScreenerClient:
    return request.app.state.dexscreener  # type: ignore[no-any-return]


def get_market_browse(
    request: Request, source: DexScreenerClient = Depends(get_dexscreener)
) -> MarketBrowse:
    """The browse list's short memory, bound to the source this request resolved.

    One instance per application. A different source object starts an empty one, so a
    list read from one source is never served as another's.
    """
    held = getattr(request.app.state, "market_browse", None)
    if not isinstance(held, MarketBrowse) or held.source is not source:
        held = MarketBrowse(source)
        request.app.state.market_browse = held
    return held


def get_geckoterminal(request: Request) -> GeckoTerminalClient:
    return request.app.state.geckoterminal  # type: ignore[no-any-return]


def get_safety_checker(request: Request) -> TokenSafetyChecker | None:
    """The token safety source, or ``None`` when the embedder built none.

    A missing checker is not a pass: the discovery read reports every row unknown with a
    reason, exactly as it did before a source existed.
    """
    return getattr(request.app.state, "safety_checker", None)


def get_quote_router(request: Request) -> QuoteRouter | None:
    """The per-chain quote ladder, built once at startup with every provider open.

    ``None`` when an embedder (an API-edge test, a scope that never started the
    lifespan) has no router; a caller must treat its alerts as absent, never invent one.
    """
    return getattr(request.app.state, "quote_router", None)


def get_market_monitor(request: Request) -> MarketMonitor | None:
    """The inline monitor, or ``None`` when observation is disabled for this process."""
    return getattr(request.app.state, "market_monitor", None)


_EMPTY_REGISTRY = PluginRegistry(include_entry_points=False)


def get_plugin_registry(request: Request) -> PluginRegistry:
    """The process catalogue, discovered once at startup and reloadable by an operator.

    Tests and embedders that do not start the production lifespan get an empty catalogue
    instead of an AttributeError. Plugin strategies then fail closed with PLUGIN_NOT_FOUND.
    """
    return cast(
        PluginRegistry,
        getattr(request.app.state, "plugin_registry", _EMPTY_REGISTRY),
    )


_EMPTY_HOST = PluginHost()


def get_plugin_host(request: Request) -> PluginHost:
    """The supervised worker pool. Absent means plugin strategies fail closed."""
    return cast(PluginHost, getattr(request.app.state, "plugin_host", _EMPTY_HOST))
