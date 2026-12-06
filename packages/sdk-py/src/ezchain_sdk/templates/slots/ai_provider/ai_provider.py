# SPDX-License-Identifier: Apache-2.0
"""Reference AI provider slot plugin. Test vectors only; no provider key is used or held."""

from __future__ import annotations

from typing import Any


class EchoProvider:
    """A deterministic echo model standing in for a provider registry entry."""

    MODEL_ID = "test-only-echo"
    PROVIDER = "test-vector"

    def models(self) -> list[dict[str, Any]]:
        return [
            {
                "model_id": self.MODEL_ID,
                "provider": self.PROVIDER,
                "context_window": 4096,
            }
        ]

    def complete(self, model_id: str, messages: list[dict[str, str]]) -> dict[str, Any]:
        last = messages[-1].get("content", "") if messages else ""
        return {
            "model_id": model_id or self.MODEL_ID,
            "content": f"echo: {last}"[:500],
            "usage": {"input_tokens": 0, "output_tokens": 0},
            "observed_at": "2026-01-01T00:00:00+00:00",
        }
