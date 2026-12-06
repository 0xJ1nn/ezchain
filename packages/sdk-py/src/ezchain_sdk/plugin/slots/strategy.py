# SPDX-License-Identifier: Apache-2.0
"""Strategy slot: signals or intents from market data, under the host's risk rules."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ...types import Candle, Fill, Intent, PluginContext
from .base import MethodContract, SlotContract, register_slot

_INTENT_KEYS = (
    "side",
    "notional_usd",
    "reason",
    "dedupe_key",
    "limit_price",
    "ttl_s",
    "size_pct",
)


@runtime_checkable
class StrategySlot(Protocol):
    """The callbacks the host may invoke on one tick. A plugin returns intents, never orders."""

    def on_start(self, ctx: PluginContext) -> None: ...

    def on_candle(self, ctx: PluginContext, candle: Candle) -> list[Intent]: ...

    def on_timer(self, ctx: PluginContext) -> list[Intent]: ...

    def on_signal(self, ctx: PluginContext, signal: object) -> list[Intent]: ...

    def on_fill(self, ctx: PluginContext, fill: Fill) -> None: ...

    def on_stop(self, ctx: PluginContext, reason: str) -> None: ...

    def state(self) -> dict[str, object]: ...


CONTRACT = register_slot(
    SlotContract(
        slot="strategy",
        kind="strategy",
        summary=(
            "Proposes intents from closed bars or a timer. The host validates every intent "
            "through Intent -> RiskDecision -> Quote -> Order -> Fill -> Journal; the plugin "
            "never signs or writes the ledger."
        ),
        methods=(
            MethodContract(
                "on_candle",
                ("ctx", "candle"),
                "intent",
                "array",
                "One intent list for the latest closed bar of the primary timeframe.",
            ),
            MethodContract(
                "on_timer",
                ("ctx",),
                "intent",
                "array",
                "One intent list when the manifest declares no primary timeframe.",
            ),
        ),
        shapes={"intent": _INTENT_KEYS},
        capabilities=("read_market", "read_account", "propose_order"),
        forbidden_fields=("api_key", "private_key", "seed_phrase", "secret", "ledger_write"),
    )
)

__all__ = ["CONTRACT", "StrategySlot"]
