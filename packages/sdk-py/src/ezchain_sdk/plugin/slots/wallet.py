# SPDX-License-Identifier: Apache-2.0
"""Wallet slot: list balances, build an unsigned transaction, ask the user's wallet."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from .base import MethodContract, SlotContract, register_slot


@dataclass(frozen=True)
class UnsignedTransaction:
    """A prepared transaction. It has no signature and carries no key material."""

    chain: str
    from_address: str
    to_address: str
    value: str
    data: str
    nonce: int
    chain_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "chain": self.chain,
            "from_address": self.from_address,
            "to_address": self.to_address,
            "value": self.value,
            "data": self.data,
            "nonce": self.nonce,
            "chain_id": self.chain_id,
        }


@runtime_checkable
class WalletConnector(Protocol):
    """A connector to the user's own wallet. The host routes the signature request."""

    def list_balances(self, address: str) -> list[dict[str, object]]: ...

    def build_transaction(self, request: Mapping[str, object]) -> UnsignedTransaction: ...

    def request_signature(self, transaction: Mapping[str, object]) -> dict[str, object]: ...


CONTRACT = register_slot(
    SlotContract(
        slot="wallet",
        kind="wallet",
        summary=(
            "Lists balances, builds an unsigned transaction and requests a signature "
            "from the user's wallet. The plugin never holds a key: signing is a request "
            "the host routes to the user's wallet, and the core records the result."
        ),
        methods=(
            MethodContract(
                "list_balances", ("address",), "balance", "array", "Own-address balances."
            ),
            MethodContract(
                "build_transaction",
                ("request",),
                "unsigned_transaction",
                "object",
                "An unsigned transaction built from host-supplied values.",
            ),
            MethodContract(
                "request_signature",
                ("transaction",),
                "signature_request",
                "object",
                "A pending request for the user's wallet to sign.",
            ),
        ),
        shapes={
            "balance": (
                "chain",
                "address",
                "symbol",
                "amount",
                "decimals",
                "source",
                "observed_at",
            ),
            "unsigned_transaction": (
                "chain",
                "from_address",
                "to_address",
                "value",
                "data",
                "nonce",
                "chain_id",
            ),
            "signature_request": ("request_id", "wallet", "unsigned_transaction", "status"),
        },
        capabilities=("read_account", "sign_request"),
        forbidden_fields=("private_key", "seed_phrase", "secret", "signature", "ledger_write"),
    )
)


__all__ = ["CONTRACT", "UnsignedTransaction", "WalletConnector"]
