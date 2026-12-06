# SPDX-License-Identifier: Apache-2.0
"""Reference output slot plugin. Test vectors only; no network call is made."""

from __future__ import annotations

from typing import Any


class OutputSink:
    """Emits receipts for host-chosen data. The URL is an invalid test host."""

    def notify(self, message: str, *, level: str = "info") -> dict[str, Any]:
        return {
            "channel": "notify",
            "id": "TEST_ONLY_NOTICE",
            "status": "sent",
            "payload": {"message": message[:500], "level": level[:16]},
        }

    def webhook(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "channel": "webhook",
            "id": "TEST_ONLY_WEBHOOK",
            "status": "pending",
            "payload": {"host": "example.invalid", "keys": sorted(payload)[:20]},
        }

    def export(self, format: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "channel": "export",
            "id": "TEST_ONLY_EXPORT",
            "status": "sent",
            "payload": {"format": format[:16], "rows": len(rows)},
        }
