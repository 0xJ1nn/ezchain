# SPDX-License-Identifier: AGPL-3.0-or-later
"""The composition root's contract with the routes.

The app wires its collaborators onto ``app.state`` during startup. A route that runs
before that wiring, or a deployment whose root forgot a collaborator, must fail loudly
instead of returning a made-up "unavailable" answer that looks like a normal refusal. Each
accessor here names the collaborator it needs and raises at composition time, so the
problem is a startup failure rather than a dead branch reachable in production.
"""

from __future__ import annotations

from typing import Any, cast

from fastapi import Request

from ezchain_engine import OrderExecutor


def require_order_executor(request: Request) -> OrderExecutor:
    """The paper order executor the composition root wired, or a startup error."""
    executor = getattr(request.app.state, "order_executor", None)
    if executor is None:
        raise RuntimeError(
            "the composition root did not wire app.state.order_executor; "
            "refusing to serve an order route without it"
        )
    return cast(OrderExecutor, executor)


def verify_composition(app: Any) -> None:
    """Fail startup when a collaborator every order route needs is missing."""
    missing = [name for name in ("order_executor",) if getattr(app.state, name, None) is None]
    if missing:
        raise RuntimeError(
            "the composition root did not wire "
            + ", ".join(f"app.state.{name}" for name in missing)
        )


__all__ = ["require_order_executor", "verify_composition"]
