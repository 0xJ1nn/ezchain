# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only token balances from a chain's documented JSON-RPC.

The ledger-side verifier asks one question per held position: what does the chain say this
account holds? This module is the shipped capability that answers it. It reads through the
same :class:`~ezchain_adapters.chains.rpc_simulate.JsonRpcCall` seam and endpoint resolver
as simulation, selects the request shape by family capability, and never branches on a
chain name.

Every failure is ``None`` (unknown), never zero: no endpoint, no registered support, a
malformed answer, a missing decimals field or a transport error all mean "the chain did
not answer", and the caller reports that as unverified instead of inventing a balance.
A readable zero is a real zero and is returned as such.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from .registry import support_for
from .rpc_simulate import JsonRpcCall, RpcUrlResolver, check_jsonrpc_payload

# ERC-20 selectors: balanceOf(address) and decimals().
_BALANCE_OF = "70a08231"
_DECIMALS = "313ce567"
_SVM_OPTIONS = {"encoding": "jsonParsed"}


def _hex_quantity(payload: dict[str, Any]) -> int | None:
    value = payload.get("result")
    if not isinstance(value, str) or not value.startswith("0x") or len(value) <= 2:
        return None
    try:
        return int(value, 16)
    except ValueError:
        return None


def _evm_address(value: str) -> str | None:
    text = value.strip().lower().removeprefix("0x")
    if len(text) != 40:
        return None
    try:
        int(text, 16)
    except ValueError:
        return None
    return text


@dataclass(frozen=True)
class RpcChainBalanceReader:
    """A :class:`~ezchain_api.services.onchain.ChainBalanceReader` over JSON-RPC."""

    urls: RpcUrlResolver
    call: JsonRpcCall

    async def token_balance(
        self, *, chain: str, address: str, token_address: str
    ) -> Decimal | None:
        """The account's token quantity, or ``None`` when the chain did not answer."""
        support = support_for(chain)
        url = self.urls.url_for(chain)
        if support is None or url is None or not address or not token_address:
            return None
        try:
            if support.family == "evm":
                return await self._evm(url, address=address, token_address=token_address)
            if support.family == "svm":
                return await self._svm(url, address=address, token_address=token_address)
        except Exception:  # noqa: BLE001 - an unreadable chain is unknown, never zero
            return None
        return None

    async def _evm(self, url: str, *, address: str, token_address: str) -> Decimal | None:
        owner = _evm_address(address)
        token = _evm_address(token_address)
        if owner is None or token is None:
            return None
        decimals_payload = check_jsonrpc_payload(
            await self.call.call(
                url, "eth_call", [{"to": "0x" + token, "data": "0x" + _DECIMALS}, "latest"]
            )
        )
        decimals = _hex_quantity(decimals_payload)
        if decimals is None:
            return None
        balance_payload = check_jsonrpc_payload(
            await self.call.call(
                url,
                "eth_call",
                [
                    {"to": "0x" + token, "data": "0x" + _BALANCE_OF + owner.rjust(64, "0")},
                    "latest",
                ],
            )
        )
        raw = _hex_quantity(balance_payload)
        if raw is None:
            return None
        return Decimal(raw).scaleb(-decimals)

    async def _svm(self, url: str, *, address: str, token_address: str) -> Decimal | None:
        payload = check_jsonrpc_payload(
            await self.call.call(
                url, "getTokenAccountsByOwner", [address, {"mint": token_address}, _SVM_OPTIONS]
            )
        )
        result = payload.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("value"), list):
            return None
        total = Decimal(0)
        for account in result["value"]:
            try:
                amount = account["account"]["data"]["parsed"]["info"]["tokenAmount"][
                    "uiAmountString"
                ]
                total += Decimal(amount)
            except (KeyError, TypeError, InvalidOperation):
                return None
        return total


__all__ = ["RpcChainBalanceReader"]
