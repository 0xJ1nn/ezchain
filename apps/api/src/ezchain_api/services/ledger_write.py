# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one function that turns journal entries into ledger rows, for every book."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ezchain_core import LedgerEntry

from ..models import LedgerEntryRow


def append_group(
    session: Session,
    entries: Iterable[LedgerEntry],
    *,
    group_id: str,
    book: str,
    stamp: datetime,
    attribution: Callable[[LedgerEntry], Mapping[str, Any]] | None = None,
) -> None:
    """Stage one group's rows. The caller seals and commits them in its own transaction.

    ``attribution`` names who and what each leg belongs to. It is part of the entry, so
    the seal over the persisted tape covers it.
    """
    for entry in entries:
        extra = attribution(entry) if attribution is not None else {}
        stamped = replace(entry, group_id=group_id, created_at=stamp, book=book, **extra)
        session.add(LedgerEntryRow(**stamped.to_row(group_id)))


__all__ = ["append_group"]
