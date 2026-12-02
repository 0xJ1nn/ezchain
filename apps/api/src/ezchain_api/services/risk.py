# SPDX-License-Identifier: AGPL-3.0-or-later
"""Risk settings: the one place that resolves a check's effective mode.

The taxonomy says whether a finding is integrity or choice; the settings say how a
person's choice limit is handled. Automation is not a setting: every choice finding
refuses an agent, a strategy or a plugin, so ``automated`` is decided by the actor and
never by a request field.
"""

from __future__ import annotations

from typing import Any

from ezchain_core.reason_codes import CHOICE_REASON_CODES, message_for
from ezchain_core.risk import ChoicePolicy

from ..config import Settings


def choice_policy(settings: Settings) -> ChoicePolicy:
    """The person's per-limit settings, with warn as the default for every check."""
    return ChoicePolicy(overrides=settings.choice_limit_modes)


def describe_checks(settings: Settings) -> dict[str, Any]:
    """The choice limits and the mode that applies to each kind of caller."""
    policy = choice_policy(settings)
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
