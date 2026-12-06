# SPDX-License-Identifier: Apache-2.0
"""Contract probe for the AI provider reference plugin. Stdlib only; run by the host CLI."""

from __future__ import annotations

from ai_provider import EchoProvider  # type: ignore[import-not-found]


def run() -> dict[str, object]:
    impl = EchoProvider()
    return {
        "slot": "ai_provider",
        "plugin": "template.ai_provider.echo_provider",
        "methods": {
            "models": {"ok": True, "value": impl.models()},
            "complete": {
                "ok": True,
                "value": impl.complete("test-only-echo", [{"role": "user", "content": "hello"}]),
            },
        },
    }
