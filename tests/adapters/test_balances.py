# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only token balances over documented JSON-RPC (GH-460).

The reader is the shipped chain capability the ledger verifier was missing. Each test
pins the request shape and the rule that matters: an answer it cannot read is ``None``
(unknown), never zero; a readable zero is a real zero.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from ezchain_adapters.chains.balances import RpcChainBalanceReader
from ezchain_adapters.chains.rpc_simulate import MappingRpcUrlResolver

BASE = "base"
SOLANA = "solana"
TOKEN_EVM = "0xAbC0000000000000000000000000000000000001"
OWNER_EVM = "0xDeF0000000000000000000000000000000000002"
TOKEN_SVM = "Mint1111111111111111111111111111111111111111"
OWNER_SVM = "Owner111111111111111111111111111111111111111"


class FakeCall:
    """One JSON-RPC answer per call, or an exception to raise."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, list[object]]] = []

    async def call(self, url: str, method: str, params: list[object]) -> dict[str, Any]:
        self.calls.append((url, method, params))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def reader(call: FakeCall, chains: dict[str, str] | None = None) -> RpcChainBalanceReader:
    urls = (
        {BASE: "https://rpc.invalid", SOLANA: "https://svm.invalid"} if chains is None else chains
    )
    return RpcChainBalanceReader(urls=MappingRpcUrlResolver(urls), call=call)


@pytest.mark.asyncio
async def test_an_evm_balance_is_read_in_token_units() -> None:
    call = FakeCall({"result": "0x12"}, {"result": hex(2 * 10**18)})

    balance = await reader(call).token_balance(
        chain=BASE, address=OWNER_EVM, token_address=TOKEN_EVM
    )

    assert balance == Decimal("2")
    (_, decimals_method, decimals_params), (_, balance_method, balance_params) = call.calls
    assert decimals_method == "eth_call"
    assert balance_method == "eth_call"
    assert decimals_params[0]["data"] == "0x313ce567"
    assert balance_params[0]["to"] == TOKEN_EVM.lower()
    assert balance_params[0]["data"] == "0x70a08231" + OWNER_EVM.lower()[2:].rjust(64, "0")


@pytest.mark.asyncio
async def test_an_evm_answer_without_decimals_is_unknown_not_zero() -> None:
    call = FakeCall({"result": "0x"})

    balance = await reader(call).token_balance(
        chain=BASE, address=OWNER_EVM, token_address=TOKEN_EVM
    )

    assert balance is None


@pytest.mark.asyncio
async def test_a_malformed_evm_balance_is_unknown_not_zero() -> None:
    call = FakeCall({"result": "0x12"}, {"result": "not-hex"})

    assert (
        await reader(call).token_balance(chain=BASE, address=OWNER_EVM, token_address=TOKEN_EVM)
        is None
    )


@pytest.mark.asyncio
async def test_a_solana_owner_sums_every_token_account_for_the_mint() -> None:
    call = FakeCall(
        {
            "result": {
                "value": [
                    {
                        "account": {
                            "data": {"parsed": {"info": {"tokenAmount": {"uiAmountString": "1.5"}}}}
                        }
                    },
                    {
                        "account": {
                            "data": {
                                "parsed": {"info": {"tokenAmount": {"uiAmountString": "2.25"}}}
                            }
                        }
                    },
                ]
            }
        }
    )

    balance = await reader(call).token_balance(
        chain=SOLANA, address=OWNER_SVM, token_address=TOKEN_SVM
    )

    assert balance == Decimal("3.75")
    url, method, params = call.calls[0]
    assert (url, method) == ("https://svm.invalid", "getTokenAccountsByOwner")
    assert params == [OWNER_SVM, {"mint": TOKEN_SVM}, {"encoding": "jsonParsed"}]


@pytest.mark.asyncio
async def test_a_solana_account_without_an_exact_amount_is_unknown() -> None:
    call = FakeCall({"result": {"value": [{"account": {"data": {}}}]}})

    assert (
        await reader(call).token_balance(chain=SOLANA, address=OWNER_SVM, token_address=TOKEN_SVM)
        is None
    )


@pytest.mark.asyncio
async def test_a_readable_zero_is_a_real_zero() -> None:
    call = FakeCall({"result": {"value": []}})

    assert await reader(call).token_balance(
        chain=SOLANA, address=OWNER_SVM, token_address=TOKEN_SVM
    ) == Decimal(0)


@pytest.mark.asyncio
async def test_an_unconfigured_chain_makes_no_request() -> None:
    call = FakeCall()

    assert (
        await reader(call, chains={}).token_balance(
            chain=BASE, address=OWNER_EVM, token_address=TOKEN_EVM
        )
        is None
    )
    assert call.calls == []


@pytest.mark.asyncio
async def test_a_family_without_a_balance_shape_is_unknown() -> None:
    call = FakeCall()

    assert (
        await reader(call, chains={"ton": "https://ton.invalid"}).token_balance(
            chain="ton", address="owner", token_address="token"
        )
        is None
    )
    assert call.calls == []


@pytest.mark.asyncio
async def test_a_transport_error_is_unknown_not_zero() -> None:
    call = FakeCall(RuntimeError("rpc down"))

    assert (
        await reader(call).token_balance(chain=BASE, address=OWNER_EVM, token_address=TOKEN_EVM)
        is None
    )
