# SPDX-License-Identifier: Apache-2.0
"""Contract probe for the wallet reference plugin. Stdlib only; run by the host CLI."""

from __future__ import annotations

from wallet import UserWallet  # type: ignore[import-not-found]


def run() -> dict[str, object]:
    impl = UserWallet()
    transaction = impl.build_transaction({"chain": "solana", "value": "1"})
    return {
        "slot": "wallet",
        "plugin": "template.wallet.user_wallet",
        "methods": {
            "list_balances": {
                "ok": True,
                "value": impl.list_balances("TEST_ONLY_WALLET_ADDRESS"),
            },
            "build_transaction": {"ok": True, "value": transaction},
            "request_signature": {"ok": True, "value": impl.request_signature(transaction)},
        },
    }
