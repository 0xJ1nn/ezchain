# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one lock every writer of the paper account's exits and fills takes."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


def lock_paper_account(session: Session) -> None:
    """Hold the paper account until this transaction ends.

    A fill looks for armed exits and then writes its own, so nobody may arm one in
    between. PostgreSQL takes a transaction-scoped advisory lock: it is released by the
    commit or rollback, and taking it twice in one transaction is harmless. SQLite needs
    nothing here, because a fill holds its single write lock from the moment it claims
    the order.
    """
    if session.get_bind().dialect.name == "postgresql":
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "paper:account"}
        )


__all__ = ["lock_paper_account"]
