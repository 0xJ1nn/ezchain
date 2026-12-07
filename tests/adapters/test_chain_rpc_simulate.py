# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only RPC simulation calls are shaped, bounded and tested against fakes.

No socket is opened: the JSON-RPC port is a fake that records the method, the URL and the
parameters. A successful simulation is a checked outcome, never a price or a fill. Forked
chain tests belong to the TESTNET-E2E bench and are named in the report, not invented here.
"""

from __future__ import annotations

import base64
from decimal import Decimal
from typing import Any

import pytest

from ezchain_adapters.chains import (
    EnvironmentRpcUrlResolver,
    MappingRpcUrlResolver,
    RpcSimulationTransport,
    SimulationDecodeError,
    SimulationError,
    simulator_for,
    support_for,
)
from ezchain_adapters.chains.rpc_simulate import HttpJsonRpcCall, evm_call_object
from ezchain_core import ApprovedIntent
from ezchain_core.reason_codes import SIMULATION_FAILED, TRANSACTION_UNDECODABLE

EVM_URL = "http://rpc.invalid/test-only-evm"
SVM_URL = "http://rpc.invalid/test-only-solana"


def approved(chain: str) -> ApprovedIntent:
    return ApprovedIntent(
        chain=chain,
        cluster="testnet",
        mint="mint-test",
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient="recipient-test",
        program_id="program-test",
        idempotency_key="idem-rpc-simulate-0001",
    )


async def built_bytes(chain: str) -> bytes:
    support = support_for(chain)
    assert support is not None
    return await support.builder().prepare(approved(chain))


class FakeRpc:
    """Scripted JSON-RPC answers; never opens a connection."""

    def __init__(self, *answers: dict[str, Any]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, list[object]]] = []

    async def call(self, url: str, method: str, params: list[object]) -> dict[str, Any]:
        self.calls.append((url, method, params))
        if not self.answers:
            raise AssertionError("the transport made an unscripted RPC call")
        return self.answers.pop(0)


def transport(rpc: FakeRpc, *, urls: dict[str, str] | None = None) -> RpcSimulationTransport:
    return RpcSimulationTransport(
        urls=MappingRpcUrlResolver(
            urls if urls is not None else {"ethereum": EVM_URL, "solana": SVM_URL}
        ),
        call=rpc,
    )


def evm_call(raw: bytes) -> dict[str, str]:
    """The call object the transport must send for these bytes."""
    return evm_call_object(raw)


@pytest.mark.asyncio
async def test_evm_uses_estimate_gas_then_call_with_the_transactions_own_fields() -> None:
    raw = await built_bytes("ethereum")
    rpc = FakeRpc(
        {"jsonrpc": "2.0", "id": 1, "result": "0x5208"},
        {"jsonrpc": "2.0", "id": 1, "result": "0x01"},
    )
    result = await transport(rpc).simulate("ethereum", raw)
    assert result == {"ok": True, "diagnostics": ("eth_estimateGas=0x5208",)}
    assert [name for _, name, _ in rpc.calls] == ["eth_estimateGas", "eth_call"]
    assert all(url == EVM_URL for url, _, _ in rpc.calls)
    # The call object, not the RLP: passing the envelope as `data` asks the node to run
    # the transaction bytes as contract code, which proves nothing about the trade.
    call = evm_call(raw)
    assert call["to"].startswith("0x") and len(call["to"]) == 42
    assert call["data"].startswith("0x")
    assert rpc.calls[0][2] == [call]
    assert rpc.calls[1][2] == [call, "latest"]


@pytest.mark.asyncio
async def test_solana_uses_simulate_transaction_without_signing() -> None:
    raw = await built_bytes("solana")
    rpc = FakeRpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "context": {"apiVersion": "4.5.0-rc.1", "slot": 530222897},
                "value": {"err": None, "logs": ["Program log: accepted", 123]},
            },
        }
    )
    result = await transport(rpc).simulate("solana", raw)
    assert result == {"ok": True, "diagnostics": ("Program log: accepted",)}
    assert len(rpc.calls) == 1
    url, method, params = rpc.calls[0]
    assert url == SVM_URL
    assert method == "simulateTransaction"
    assert params[0] == base64.b64encode(raw).decode("ascii")
    assert params[1]["sigVerify"] is False
    assert params[1]["replaceRecentBlockhash"] is True


@pytest.mark.asyncio
async def test_a_reverted_transaction_is_a_failure_not_a_success() -> None:
    raw = await built_bytes("ethereum")
    rpc = FakeRpc({"jsonrpc": "2.0", "id": 1, "result": "0x0"})
    result = await transport(rpc).simulate("ethereum", raw)
    assert result == {"ok": False, "error": SIMULATION_FAILED}
    assert len(rpc.calls) == 1  # eth_call is never reached after a failed estimate


@pytest.mark.asyncio
async def test_a_solana_error_is_a_failure_not_a_success() -> None:
    raw = await built_bytes("solana")
    rpc = FakeRpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "context": {"apiVersion": "4.5.0-rc.1", "slot": 530222897},
                "value": {"err": "InstructionError", "logs": []},
            },
        }
    )
    result = await transport(rpc).simulate("solana", raw)
    assert result == {"ok": False, "error": SIMULATION_FAILED}


@pytest.mark.asyncio
async def test_the_recorded_real_devnet_answer_is_readable() -> None:
    """The answer a real devnet RPC returned for the published fixture.

    Recorded in docs/evidence/testnet-rehearsal/README.md: HTTP 200 with the outcome
    nested under result.value. It is an expired blockhash, so the parser must report a
    failed simulation, not "no readable outcome" - the mismatch this test pins.
    """
    raw = await built_bytes("solana")
    rpc = FakeRpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "context": {"apiVersion": "4.5.0-rc.1", "slot": 530222897},
                "value": {
                    "accounts": None,
                    "err": "BlockhashNotFound",
                    "logs": [],
                    "returnData": None,
                    "unitsConsumed": 0,
                },
            },
        }
    )
    result = await transport(rpc).simulate("solana", raw)
    assert result == {"ok": False, "error": SIMULATION_FAILED}


@pytest.mark.asyncio
async def test_the_flat_fake_shape_is_not_a_real_solana_answer() -> None:
    """result.err is the shape the old fakes used; a real answer nests it under value."""
    raw = await built_bytes("solana")
    rpc = FakeRpc(
        {"jsonrpc": "2.0", "id": 1, "result": {"err": None, "logs": ["Program log: accepted"]}}
    )
    with pytest.raises(SimulationDecodeError):
        await transport(rpc).simulate("solana", raw)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "revert"}},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 2, "result": "0x1", "extra": "unexpected"},
        {"jsonrpc": "2.0", "id": 1, "result": "not-hex"},
        ["not", "an", "object"],
    ],
)
async def test_ambiguous_or_invalid_rpc_answers_refuse(answer: object) -> None:
    raw = await built_bytes("ethereum")
    rpc = FakeRpc(answer)  # type: ignore[arg-type]
    with pytest.raises(SimulationDecodeError) as raised:
        await transport(rpc).simulate("ethereum", raw)
    assert raised.value.code == TRANSACTION_UNDECODABLE


@pytest.mark.asyncio
async def test_an_unconfigured_chain_refuses_before_any_call() -> None:
    raw = await built_bytes("ethereum")
    rpc = FakeRpc()
    with pytest.raises(SimulationDecodeError):
        await transport(rpc, urls={}).simulate("ethereum", raw)
    assert rpc.calls == []


@pytest.mark.asyncio
async def test_an_unregistered_chain_refuses_before_any_call() -> None:
    rpc = FakeRpc()
    with pytest.raises(SimulationDecodeError):
        await transport(rpc).simulate("not-a-chain", b"TEST_ONLY_bytes-0001")
    assert rpc.calls == []


@pytest.mark.asyncio
async def test_a_family_without_a_simulation_spec_refuses() -> None:
    rpc = FakeRpc()
    urls = MappingRpcUrlResolver({"ton": "http://rpc.invalid/test-only-ton"})
    with pytest.raises(SimulationDecodeError):
        await RpcSimulationTransport(urls=urls, call=rpc).simulate("ton", b"TEST_ONLY_bytes-0001")
    assert rpc.calls == []


@pytest.mark.asyncio
async def test_a_fake_rpc_drives_the_chain_simulator_end_to_end() -> None:
    raw = await built_bytes("ethereum")
    rpc = FakeRpc(
        {"jsonrpc": "2.0", "id": 1, "result": "0x5208"},
        {"jsonrpc": "2.0", "id": 1, "result": "0x01"},
    )
    simulator = simulator_for("ethereum", transport(rpc))
    assert simulator is not None
    result = await simulator.simulate(approved("ethereum"), raw)
    assert result.chain == "ethereum"
    assert result.approved_digest == approved("ethereum").digest
    assert result.diagnostics == ("eth_estimateGas=0x5208",)


@pytest.mark.asyncio
async def test_a_failed_rpc_simulation_becomes_a_typed_refusal() -> None:
    raw = await built_bytes("solana")
    rpc = FakeRpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"context": {"slot": 1}, "value": {"err": "InstructionError"}},
        }
    )
    simulator = simulator_for("solana", transport(rpc))
    assert simulator is not None
    with pytest.raises(SimulationError) as raised:
        await simulator.simulate(approved("solana"), raw)
    assert raised.value.code == SIMULATION_FAILED


def test_environment_resolver_reads_only_the_named_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("EZCHAIN_TEST_ONLY_RPC", raising=False)
    resolver = EnvironmentRpcUrlResolver({"ethereum": "EZCHAIN_TEST_ONLY_RPC"})
    assert resolver.url_for("ethereum") is None
    assert resolver.url_for("solana") is None
    monkeypatch.setenv("EZCHAIN_TEST_ONLY_RPC", EVM_URL)
    assert resolver.url_for("ethereum") == EVM_URL


@pytest.mark.asyncio
async def test_an_empty_hex_result_is_a_refusal_not_a_simulation() -> None:
    """`eth_call` answers `0x` for an address with no code, which proves nothing ran."""
    raw = await built_bytes("ethereum")
    rpc = FakeRpc(
        {"jsonrpc": "2.0", "id": 1, "result": "0x5208"}, {"jsonrpc": "2.0", "id": 1, "result": "0x"}
    )
    with pytest.raises(SimulationDecodeError):
        await transport(rpc).simulate("ethereum", raw)


# A hosted endpoint puts its key in the URL, and `httpx.HTTPStatusError` renders the full
# URL. A non-2xx answer is the most likely failure (a wrong, expired or rate-limited key),
# so it is the one that must never reach a log with the endpoint attached.
CREDENTIAL_URLS = (
    "https://user:s3cret@example.invalid/rpc",
    "https://mainnet.example.invalid/?api-key=SECRET123",
    "https://example.invalid/v2/SECRET456",
)


@pytest.mark.asyncio
@pytest.mark.parametrize("url", CREDENTIAL_URLS)
async def test_a_non_2xx_answer_names_the_status_and_never_the_endpoint(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kwargs: client)
    with pytest.raises(SimulationDecodeError) as raised:
        await HttpJsonRpcCall().call(url, "eth_call", [{}])
    message = str(raised.value)
    assert "401" in message
    for secret in ("s3cret", "SECRET123", "SECRET456", "example.invalid"):
        assert secret not in message


@pytest.mark.asyncio
async def test_a_transport_failure_names_no_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused " + str(request.url))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kwargs: client)
    with pytest.raises(SimulationDecodeError) as raised:
        await HttpJsonRpcCall().call(CREDENTIAL_URLS[1], "eth_call", [{}])
    message = str(raised.value)
    assert "SECRET123" not in message and "example.invalid" not in message
