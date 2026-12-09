# SPDX-License-Identifier: AGPL-3.0-or-later
"""Startup bootstrap: schema, genesis and kill-switch seed, retried until it succeeds.

The database can be down when the process starts and come up later (docs/INFRA.md §6:
liveness does not depend on the database). Readiness must not report ready before the
bootstrap has succeeded: a reachable database at the Alembic head without the paper
genesis would serve an account with no cash. The lifespan makes the first attempt;
``/readyz`` retries while it has not succeeded, and success is final for the process.
"""

from __future__ import annotations

import logging
import threading

from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .db import create_schema, session_factory
from .services.paper import ensure_genesis
from .services.system_flags import seed_kill_switch

logger = logging.getLogger(__name__)


class BootstrapState:
    """One bootstrap per process, shared by the lifespan and the readiness probe."""

    def __init__(self) -> None:
        self._done = False
        self._lock = threading.Lock()

    @property
    def done(self) -> bool:
        return self._done

    def attempt(self, settings: Settings) -> bool:
        """Run the bootstrap once; safe to call from concurrent readiness probes."""
        if self._done:
            return True
        with self._lock:
            if self._done:
                return True
            try:
                if settings.auto_create_schema:
                    create_schema()
                with session_factory()() as session:
                    ensure_genesis(session, settings.paper_starting_cash_usd)
                    seed_kill_switch(session, settings)
            except SQLAlchemyError as exc:
                logger.warning("startup bootstrap pending; retrying on /readyz: %s", exc)
                return False
            self._done = True
            return True
