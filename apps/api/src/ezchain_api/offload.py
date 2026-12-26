# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run blocking database work off the event loop, and bound who may hold a session."""

from __future__ import annotations

import asyncio
import contextvars
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from sqlalchemy.orm import Session

_T = TypeVar("_T")
_UNSET = object()


async def on_worker(work: Callable[..., _T], *args: Any, **kwargs: Any) -> _T:
    """Run one stretch of blocking database work on a worker thread.

    SQLite makes a writer wait for the write lock, up to its busy timeout, and that wait
    must not stop the loop from answering other requests. A session is only ever used by
    one thread at a time: if the caller is cancelled (its response budget expired), the
    cancellation is delivered after the work has finished, so nobody rolls back or closes
    a session a worker is still writing with. Context variables the work sets are carried
    back, because a thread runs in a copy of the caller's context.
    """
    context = contextvars.copy_context()
    task = asyncio.ensure_future(
        asyncio.get_running_loop().run_in_executor(None, lambda: context.run(work, *args, **kwargs))
    )
    cancelled: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError as exc:
            cancelled = exc
    for variable, value in context.items():
        if variable.get(_UNSET) is not value:
            variable.set(value)
    if cancelled is not None:
        # The outcome is in the database, where the caller reads it back.
        task.exception()
        raise cancelled
    return task.result()


_SLOT = "request_slot"


class RequestSlot:
    """One request's right to hold a session. Releasing twice is harmless."""

    def __init__(self, slots: asyncio.Semaphore) -> None:
        self._slots = slots
        self._held = False

    async def acquire(self) -> None:
        if not self._held:
            await self._slots.acquire()
            self._held = True

    def release(self) -> None:
        if self._held:
            self._held = False
            self._slots.release()

    def attach(self, session: Session) -> None:
        session.info[_SLOT] = self


def end_session_use(session: Session) -> None:
    """Close a session whose request goes on without the database, such as a stream."""
    session.close()
    slot = session.info.get(_SLOT)
    if isinstance(slot, RequestSlot):
        slot.release()


@asynccontextmanager
async def provider_wait(session: Session, *, commit: bool = True) -> AsyncIterator[None]:
    """Hold neither a connection nor a request slot while a provider is awaited.

    A provider's request budget can queue a call for seconds. ``commit=False`` is for a
    wait before the caller's own work is due to be saved: an open transaction is then left
    alone, and its connection and slot are kept.
    """
    if commit:
        await on_worker(session.commit)
    slot = session.info.get(_SLOT)
    if not isinstance(slot, RequestSlot) or session.in_transaction():
        yield
        return
    slot.release()
    try:
        yield
    finally:
        await slot.acquire()


__all__ = ["RequestSlot", "end_session_use", "on_worker", "provider_wait"]
