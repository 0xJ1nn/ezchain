# SPDX-License-Identifier: Apache-2.0
"""Contract probe for the output reference plugin. Stdlib only; run by the host CLI."""

from __future__ import annotations

from output import OutputSink  # type: ignore[import-not-found]


def run() -> dict[str, object]:
    impl = OutputSink()
    return {
        "slot": "output",
        "plugin": "template.output.sink",
        "methods": {
            "notify": {"ok": True, "value": impl.notify("test notice")},
            "webhook": {
                "ok": True,
                "value": impl.webhook("https://example.invalid/hook", {"event": "test"}),
            },
            "export": {"ok": True, "value": impl.export("json", [{"row": 1}])},
        },
    }
