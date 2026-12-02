# SPDX-License-Identifier: AGPL-3.0-or-later
"""Risk-check schemas: the effective setting for each choice limit.

A page renders these rows and nothing else. Every code and message comes from the one
taxonomy, so the settings screen cannot invent a limit the order gate does not enforce.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class RiskCheckOut(BaseModel):
    """One choice check with the mode that applies to a person and to automation."""

    code: str
    message: str
    user_mode: Literal["warn", "stop"]
    agent_mode: Literal["warn", "stop"]


class RiskChecksOut(BaseModel):
    """Every choice limit this build enforces, in taxonomy order."""

    checks: list[RiskCheckOut]
