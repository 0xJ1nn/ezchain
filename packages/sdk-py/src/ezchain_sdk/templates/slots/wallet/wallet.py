# SPDX-License-Identifier: Apache-2.0
"""Reference wallet slot plugin. Test vectors only; the user's wallet signs, never this plugin."""

from __future__ import annotations

from typing import Any


class UserWallet:
    """Builds an unsigned transaction and asks the host to route a signature request."""

    def list_balances(self, address: str) -> list[dict[str, Any]]:
        return [
            {
                "chain": "solana",
                "address": address,
                "symbol": "SOL",
                "amount": "1.25",
                "decimals": 9,
                "source": "user-wallet-test-vector",
                "observed_at": "2026-01-01T00:00:00+00:00",
            }
        ]

    def build_transaction(self, request: dict[str, Any]) -> dict[str, Any]:
        return {
            "chain": str(request.get("chain", "solana")),
            "from_address": str(request.get("from_address", "TEST_ONLY_FROM_ADDRESS")),
            "to_address": str(request.get("to_address", "TEST_ONLY_TO_ADDRESS")),
            "value": str(request.get("value", "0")),
            "data": "",
            "nonce": 0,
            "chain_id": str(request.get("chain_id", "test-only-chain")),
        }

    def request_signature(self, transaction: dict[str, Any]) -> dict[str, Any]:
        return {
            "request_id": "TEST_ONLY_SIGNATURE_REQUEST",
            "wallet": "browser-extension",
            "unsigned_transaction": transaction,
            "status": "pending",
        }
