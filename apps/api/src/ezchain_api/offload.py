# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run blocking database work off the event loop, one thread per session at a time."""

from __future__ import annotations

import asyncio
import contextvars
from collections.abc import Callable
from typing import Any, TypeVar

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


__all__ = ["on_worker"]
