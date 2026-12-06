# SPDX-License-Identifier: Apache-2.0
"""AI provider slot: a model provider for the agent, through the provider registry."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

from .base import MethodContract, SlotContract, register_slot


@runtime_checkable
class AIProviderSlot(Protocol):
    """Mirrors the declarative provider registry without giving the plugin a key."""

    def models(self) -> list[dict[str, Any]]: ...

    def complete(self, model_id: str, messages: Sequence[Mapping[str, str]]) -> dict[str, Any]: ...


CONTRACT = register_slot(
    SlotContract(
        slot="ai_provider",
        kind="ai_provider",
        summary=(
            "Supplies chat models to the agent through the provider registry. Credentials "
            "are resolved by the host; no key, token or provider secret crosses this "
            "contract."
        ),
        methods=(
            MethodContract("models", (), "model", "array", "The models this provider exposes."),
            MethodContract(
                "complete", ("model_id", "messages"), "completion", "object", "One reply."
            ),
        ),
        shapes={
            "model": ("model_id", "provider", "context_window"),
            "completion": ("model_id", "content", "usage", "observed_at"),
        },
        capabilities=("provide_model",),
        forbidden_fields=("api_key", "private_key", "seed_phrase", "secret", "ledger_write"),
    )
)


__all__ = ["CONTRACT", "AIProviderSlot"]
