# SPDX-License-Identifier: AGPL-3.0-or-later
"""Risk-check schemas: the effective setting for each choice limit.

A page renders these rows and nothing else. Every code and message comes from the one
taxonomy, so the settings screen cannot invent a limit the order gate does not enforce.
The write body names only a person's modes: the agent's mode is never a request field.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ezchain_core.reason_codes import CHOICE_REASON_CODES
from ezchain_core.risk import LimitMode


class RiskCheckOut(BaseModel):
    """One choice check with the mode that applies to a person and to automation."""

    code: str
    message: str
    user_mode: Literal["warn", "stop"]
    agent_mode: Literal["warn", "stop"] = Field(
        description="Always stop: automation never receives a warning instead of a refusal."
    )

    @field_validator("agent_mode")
    @classmethod
    def _automation_never_warns(cls, value: str) -> str:
        if value != "stop":
            raise ValueError("agent mode is always stop")
        return value


class RiskChecksOut(BaseModel):
    """Every choice limit this build enforces, in taxonomy order."""

    checks: list[RiskCheckOut]


class RiskModesIn(BaseModel):
    """The modes a person sets for their own orders. No agent field exists to set."""

    model_config = ConfigDict(extra="forbid")

    modes: dict[str, LimitMode]

    @field_validator("modes")
    @classmethod
    def _known_checks(cls, values: dict[str, LimitMode]) -> dict[str, LimitMode]:
        unknown = sorted(set(values) - set(CHOICE_REASON_CODES))
        if unknown:
            raise ValueError("unknown checks: " + ", ".join(unknown))
        return values
