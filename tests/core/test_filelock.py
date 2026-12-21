# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one cross-process lock: exclusive, released on exit, non-blocking refuses.

The Windows branch (``msvcrt.locking``) runs only on a Windows host; what is
proven here is the contract every caller relies on, on this host's branch.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ezchain_core.filelock import exclusive_lock, exclusive_lock_fd


def test_the_lock_is_exclusive_across_descriptors(tmp_path: Path) -> None:
    lock_path = tmp_path / "store.lock"
    with exclusive_lock(lock_path):
        with pytest.raises(BlockingIOError):
            with exclusive_lock(lock_path, blocking=False):
                pass
    # Released on exit: the next owner gets it.
    with exclusive_lock(lock_path, blocking=False):
        pass


def test_the_lock_is_released_when_the_block_raises(tmp_path: Path) -> None:
    lock_path = tmp_path / "store.lock"
    with pytest.raises(RuntimeError):
        with exclusive_lock(lock_path):
            raise RuntimeError("critical section failed")
    with exclusive_lock(lock_path, blocking=False):
        pass


def test_the_descriptor_lock_is_exclusive_and_released(tmp_path: Path) -> None:
    lock_path = tmp_path / "trace.jsonl"
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    other = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        with exclusive_lock_fd(fd):
            # Locks belong to the open file description, so a second descriptor in
            # this very process must be refused too, just as another process's is.
            with pytest.raises(BlockingIOError):
                with exclusive_lock_fd(other, blocking=False):
                    pass
        with exclusive_lock_fd(other, blocking=False):
            pass
    finally:
        os.close(other)
        os.close(fd)
