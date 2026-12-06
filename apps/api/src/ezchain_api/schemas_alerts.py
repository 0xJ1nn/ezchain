# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schemas for user-defined alert rules and evaluation history."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AlertMetric = Literal["price_usd", "price_change_pct", "volume_usd"]
AlertOperator = Literal["above", "below"]
AlertEventStatus = Literal["triggered", "failed", "skipped"]


class AlertRuleIn(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    chain: str = Field(min_length=2, max_length=40)
    token_address: str = Field(min_length=2, max_length=160)
    metric: AlertMetric
    operator: AlertOperator
    threshold: str = Field(min_length=1, max_length=64)
    window_seconds: int | None = Field(default=None)
    enabled: bool = True
    cooldown_seconds: int = Field(default=0, ge=0, le=2592000)


class AlertRulePatch(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    chain: str | None = Field(default=None, min_length=2, max_length=40)
    token_address: str | None = Field(default=None, min_length=2, max_length=160)
    metric: AlertMetric | None = None
    operator: AlertOperator | None = None
    threshold: str | None = Field(default=None, min_length=1, max_length=64)
    window_seconds: int | None = None
    enabled: bool | None = None
    cooldown_seconds: int | None = Field(default=None, ge=0, le=2592000)


class AlertRuleOut(BaseModel):
    id: str
    name: str | None = None
    chain: str
    token_address: str
    metric: AlertMetric
    operator: AlertOperator
    threshold: str
    window_seconds: int | None = None
    enabled: bool
    cooldown_seconds: int = 0
    last_evaluated_at: str | None = None
    last_triggered_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class AlertEventOut(BaseModel):
    id: str
    rule_id: str
    status: AlertEventStatus
    reason_code: str | None = None
    message: str
    observed_value: str | None = None
    threshold: str | None = None
    source: str | None = None
    observed_at: str | None = None
    created_at: str | None = None


class AlertEvaluateOut(BaseModel):
    evaluated: int
    triggered: int
    failed: int
    events: list[AlertEventOut]
