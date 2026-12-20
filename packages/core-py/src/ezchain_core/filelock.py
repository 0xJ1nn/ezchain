# SPDX-License-Identifier: AGPL-3.0-or-later
"""One advisory file lock for both POSIX and Windows hosts.

The stores that serialize a check-then-write across processes (the local vault's
first-run check, the strategy outbox's claim, the agent trace log's append) all
need the same thing: an exclusive lock on a sibling lock file, released when the
critical section ends. On POSIX that is ``fcntl.flock``. Windows has no
``fcntl``; ``msvcrt.locking`` locks a byte range of the file instead, so the lock
file is opened, kept at least one byte long and locked from offset 0.

This module only wraps the lock. It decides nothing about what the lock protects.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO


def _lock(handle: TextIO, *, blocking: bool) -> None:
    if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
        import msvcrt

        handle.seek(0)
        mode = msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK
        msvcrt.locking(handle.fileno(), mode, 1)
        return
    import fcntl

    flags = fcntl.LOCK_EX
    if not blocking:
        flags |= fcntl.LOCK_NB
    fcntl.flock(handle.fileno(), flags)


def _unlock(handle: TextIO) -> None:
    if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def owner_only(path: Path) -> None:
    """Restrict ``path`` to its owner, or refuse where the platform cannot.

    A POSIX host gets mode 0600. Windows ignores the mode argument and has no
    0600: an ACL, not a mode, decides access there, so a file meant to be
    owner-only is refused instead of being written world-readable.
    """
    if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
        raise PermissionError(f"cannot restrict {path.name} to its owner on this platform")
    path.chmod(0o600)


@contextmanager
def exclusive_lock(path: os.PathLike[str] | str, *, blocking: bool = True) -> Iterator[None]:
    """Hold an exclusive advisory lock on ``path`` for the duration of the block.

    ``blocking=False`` raises ``BlockingIOError`` when another owner holds the
    lock, on both platforms.
    """
    with open(path, "a+", encoding="utf-8") as handle:
        if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
            # msvcrt locks bytes that exist; an empty lock file has none to lock.
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write("\0")
                handle.flush()
        _lock(handle, blocking=blocking)
        try:
            yield
        finally:
            _unlock(handle)


@contextmanager
def exclusive_lock_fd(fd: int, *, blocking: bool = True) -> Iterator[None]:
    """The same exclusive lock on an already-open descriptor.

    The caller owns ``fd`` and still closes it; this only takes and releases the lock.
    """
    if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    flags = fcntl.LOCK_EX
    if not blocking:
        flags |= fcntl.LOCK_NB
    fcntl.flock(fd, flags)
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
