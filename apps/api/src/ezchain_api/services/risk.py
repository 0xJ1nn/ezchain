# SPDX-License-Identifier: AGPL-3.0-or-later
"""Risk settings: the one place that resolves a check's effective mode.

The taxonomy says whether a finding is integrity or choice; the settings say how a
person's choice limit is handled. Automation is not a setting: every choice finding
refuses an agent, a strategy or a plugin, so ``automated`` is decided by the actor and
never by a request field. A person's own modes are persisted per user and override the
deployment defaults; a mode that cannot be read holds every choice limit at ``stop``.
"""

from __future__ import annotations

import logging
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core import utcnow
from ezchain_core.reason_codes import CHOICE_REASON_CODES, message_for
from ezchain_core.risk import ChoicePolicy, LimitMode

from ..actor import ACTOR_HUMAN, OrderActor
from ..config import Settings
from ..models import RiskLimitSettingRow

logger = logging.getLogger(__name__)


class RiskLimitRequiresPerson(Exception):
    """Only a person may change the limits that bind their own account."""

    status_code = 403

    def __init__(self) -> None:
        super().__init__("only a person may change their own risk limits")
        self.code = "RISK_LIMIT_REQUIRES_PERSON"


def read_user_modes(session: Session, owner: str) -> dict[str, LimitMode]:
    """The modes this person has saved, keyed by reason code.

    A stored row the taxonomy no longer knows is not quietly ignored: it makes every
    choice limit unreadable, so the caller holds the gate closed instead of guessing.
    """
    rows = session.scalars(
        select(RiskLimitSettingRow).where(RiskLimitSettingRow.user_id == owner)
    ).all()
    modes: dict[str, LimitMode] = {}
    for row in rows:
        if row.code not in CHOICE_REASON_CODES or row.mode not in ("warn", "stop"):
            raise ValueError(f"unreadable risk limit setting for {row.code}")
        modes[row.code] = cast("LimitMode", row.mode)
    return modes


def choice_policy(
    settings: Settings, *, session: Session | None = None, owner: str | None = None
) -> ChoicePolicy:
    """The effective per-limit settings: deployment defaults, then this person's rows."""
    overrides: dict[str, LimitMode] = dict(settings.choice_limit_modes)
    if session is not None and owner:
        try:
            overrides.update(read_user_modes(session, owner))
        except Exception:  # noqa: BLE001 - an unreadable limit must never loosen a gate
            logger.exception("risk limits unreadable; holding every choice limit")
            overrides.update({code: "stop" for code in CHOICE_REASON_CODES})
    return ChoicePolicy(overrides=overrides)


def describe_checks(
    settings: Settings, *, session: Session | None = None, owner: str | None = None
) -> dict[str, Any]:
    """The choice limits and the mode that applies to each kind of caller."""
    policy = choice_policy(settings, session=session, owner=owner)
    return {
        "checks": [
            {
                "code": code,
                "message": message_for(code),
                "user_mode": policy.mode_for(code, automated=False),
                "agent_mode": policy.mode_for(code, automated=True),
            }
            for code in CHOICE_REASON_CODES
        ]
    }


def update_user_modes(
    session: Session,
    settings: Settings,
    owner: str,
    modes: dict[str, LimitMode],
    actor: OrderActor | None = None,
) -> dict[str, Any]:
    """Persist one person's mode for the named checks and return the effective rows.

    Only a person may change these rows. An agent key and the person it acts for share one
    ``owner`` string, so an agent could otherwise lower the very limit that binds it: a
    person sets ``SIZE_ABOVE_MAX = stop``, a scoped key rewrites it to ``warn``, and the
    person's next manual order fills at a size they had refused. Decision 3 is explicit
    that a limit the user sets as hard stays hard, so the refusal is on the write, before
    any row is touched — the same shape ``services/buckets.py`` and
    ``services/approvals.py`` already use.
    """
    if actor is None or actor.kind != ACTOR_HUMAN:
        raise RiskLimitRequiresPerson()
    unknown = sorted(set(modes) - set(CHOICE_REASON_CODES))
    if unknown:
        raise ValueError("unknown checks: " + ", ".join(unknown))
    stamp = utcnow()
    for code, mode in modes.items():
        row = session.get(RiskLimitSettingRow, (owner, code))
        if row is None:
            row = RiskLimitSettingRow(user_id=owner, code=code, mode=mode)
            session.add(row)
        row.mode = mode
        row.updated_at = stamp
        row.updated_by_kind = actor.kind
        row.updated_by_id = actor.id
    session.commit()
    return describe_checks(settings, session=session, owner=owner)
