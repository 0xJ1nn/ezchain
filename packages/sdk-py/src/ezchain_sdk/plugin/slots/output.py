# SPDX-License-Identifier: Apache-2.0
"""Output slot: notify, webhook and export, with no ledger or key access."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

from .base import MethodContract, SlotContract, register_slot


@runtime_checkable
class OutputSlot(Protocol):
    """A destination for host-chosen data. A plugin emits; it never reads money state."""

    def notify(self, message: str, *, level: str = "info") -> dict[str, Any]: ...

    def webhook(self, url: str, payload: Mapping[str, Any]) -> dict[str, Any]: ...

    def export(self, format: str, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]: ...


CONTRACT = register_slot(
    SlotContract(
        slot="output",
        kind="output",
        summary=(
            "Notifies, posts a webhook or exports data the host hands it. It reads no "
            "account or ledger state and holds no key; network hosts are declared in the "
            "manifest before the plugin runs."
        ),
        methods=(
            MethodContract("notify", ("message", "level"), "receipt", "object", "A receipt."),
            MethodContract("webhook", ("url", "payload"), "receipt", "object", "A receipt."),
            MethodContract("export", ("format", "rows"), "receipt", "object", "A receipt."),
        ),
        shapes={"receipt": ("channel", "id", "status", "payload")},
        capabilities=("emit_output",),
        forbidden_fields=("api_key", "private_key", "seed_phrase", "secret", "ledger_write"),
    )
)


__all__ = ["CONTRACT", "OutputSlot"]
