# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only JSON-RPC simulation transport for EVM and Solana.

:class:`ChainSimulator` owns the decision: it binds built bytes to an approval before any
network call and compares what comes back. This module is only the transport beneath it. It
asks a configured RPC for `eth_estimateGas` and `eth_call` on EVM chains, with the built
transaction's own `to`, `value` and `data` as the call object, and `simulateTransaction` on
Solana — all read-only, keyless calls. It never signs, never sends a transaction and never
turns a response into a balance, a price or a fill.

The URL is configuration, not a constant: a resolver supplied by the deployment names it
per chain. No URL is bundled here, and an unconfigured chain refuses before a request is
made. URLs can carry credentials, so no error message or diagnostic includes one. The real
HTTP call is an injected port; tests supply a fake and contact no network.
"""

from __future__ import annotations

import base64
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from ezchain_core.reason_codes import SIMULATION_FAILED

from .evm import rlp_decode
from .registry import support_for
from .simulate import SimulationDecodeError

_JSONRPC_FIELDS = frozenset({"jsonrpc", "id", "result", "error"})
_HEX_RESULT = re.compile(r"^0x[0-9a-fA-F]*$")
_SOLANA_OPTIONS = {
    "encoding": "base64",
    "replaceRecentBlockhash": True,
    "sigVerify": False,
    "commitment": "processed",
}


@runtime_checkable
class JsonRpcCall(Protocol):
    """One JSON-RPC request. The URL and parameter shape come from this module."""

    async def call(self, url: str, method: str, params: list[object]) -> dict[str, Any]: ...


@runtime_checkable
class RpcUrlResolver(Protocol):
    """The configured RPC endpoint for a chain, or ``None`` when it has none."""

    def url_for(self, chain: str) -> str | None: ...


@dataclass(frozen=True)
class MappingRpcUrlResolver:
    """Endpoints supplied by the deployment's validated configuration."""

    urls: Mapping[str, str]

    def url_for(self, chain: str) -> str | None:
        value = self.urls.get(chain)
        return value if isinstance(value, str) and value else None


@dataclass(frozen=True)
class EnvironmentRpcUrlResolver:
    """Endpoints read from named environment variables.

    The chain-to-variable map is supplied by the deployment, so no chain name or URL is
    invented here. An unset or empty variable is an unconfigured chain, not a default
    public endpoint.
    """

    variables: Mapping[str, str]

    def url_for(self, chain: str) -> str | None:
        name = self.variables.get(chain)
        if not name:
            return None
        value = os.environ.get(name)
        return value if isinstance(value, str) and value else None


class HttpJsonRpcCall:
    """The real POST, used only when a deployment injects it.

    Kept out of the test path: a fake satisfies :class:`JsonRpcCall`, so no unit test
    opens a socket. The timeout bounds an unreachable endpoint rather than hanging a
    wallet prompt.
    """

    def __init__(self, *, timeout: float = 10.0) -> None:
        self.timeout = timeout

    async def call(self, url: str, method: str, params: list[object]) -> dict[str, Any]:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    url,
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                )
                # Hosted RPC endpoints put the key in the URL, and `HTTPStatusError`
                # renders the full URL in its message. A non-2xx answer is a refusal that
                # names the status and never the endpoint, so an expired or rate-limited
                # key cannot be recorded by whatever logs the refusal.
                if response.status_code >= 400:
                    raise SimulationDecodeError(f"the RPC endpoint answered {response.status_code}")
                payload = response.json()
        except httpx.HTTPError:
            raise SimulationDecodeError("the RPC endpoint could not be reached") from None
        return check_jsonrpc_payload(payload)


def check_jsonrpc_payload(payload: object) -> dict[str, Any]:
    """Exactly one JSON-RPC answer, with no error and no fields we did not ask for."""
    if not isinstance(payload, dict) or not set(payload).issubset(_JSONRPC_FIELDS):
        raise SimulationDecodeError("the RPC answer is not a single JSON-RPC response")
    if payload.get("error") is not None:
        raise SimulationDecodeError(SIMULATION_FAILED)
    if "result" not in payload:
        raise SimulationDecodeError("the RPC answer has no result")
    return payload


def require_hex_result(payload: dict[str, Any]) -> str:
    """A readable hex quantity; anything else is unknown, never zero."""
    value = payload["result"]
    if not isinstance(value, str) or not _HEX_RESULT.fullmatch(value):
        raise SimulationDecodeError("the RPC answer has no readable hex quantity")
    return value


def require_nonempty_hex_result(payload: dict[str, Any]) -> str:
    """A readable hex value that is not the empty result, which proves nothing ran.

    ``eth_call`` answers ``0x`` both for a call to an address with no code and for a
    contract that returned nothing. Reading it as a pass would make the simulation
    succeed without the transaction being executed, which is the "unknown read as
    success" this boundary refuses everywhere else.
    """
    value = require_hex_result(payload)
    if value == "0x":
        raise SimulationDecodeError("the RPC answer is empty, so nothing was executed")
    return value


def evm_call_object(raw: bytes) -> dict[str, str]:
    """The call object for an EVM read-only simulation of a built legacy transaction.

    ``eth_call`` and ``eth_estimateGas`` take a *call object*, not transaction bytes: the
    message is executed as ``from``, ``to``, ``value`` and ``data``. Passing the RLP as
    ``data`` asks the node to run the transaction envelope as contract bytecode, which
    either reverts or returns ``0x`` and proves nothing. The envelope's own fields are
    what the node should execute, so this reads them out of the RLP.

    ``from`` is not named: the sender is recovered from a secp256k1 signature, which this
    module deliberately does not implement, and the built envelope here is unsigned. A
    node with no ``from`` simulates from the zero address, so the call proves the built
    destination and calldata execute — not that this particular sender's balance and
    allowance allow it. That limit is stated in ``docs/LIVE-EXECUTION.md`` §9 rather than
    papered over.
    """
    item = rlp_decode(raw)
    if not isinstance(item, list) or len(item) != 9:
        raise SimulationDecodeError("the transaction is not a legacy RLP transaction")
    to, value, data = item[3], item[4], item[5]
    if not isinstance(to, bytes) or len(to) != 20:
        raise SimulationDecodeError("the transaction has no contract to call")
    if not isinstance(value, bytes):
        raise SimulationDecodeError("the transaction has no readable value")
    if not isinstance(data, bytes):
        raise SimulationDecodeError("the transaction has no readable data")
    return {
        "to": "0x" + to.hex(),
        "value": _hex_quantity(value),
        "data": "0x" + data.hex(),
    }


def _hex_quantity(value: bytes) -> str:
    """A minimal big-endian hex quantity, ``0x0`` for an empty or zero value."""
    return hex(int.from_bytes(value, "big"))


@dataclass(frozen=True)
class RpcSimulationTransport:
    """A :class:`SimulationTransport` over read-only JSON-RPC calls.

    Chain selection is a registry capability lookup: an EVM family gets the two EVM calls,
    an SVM family gets `simulateTransaction`, and every other family has no simulation
    spec and refuses. There is no chain-name branch here.
    """

    urls: RpcUrlResolver
    call: JsonRpcCall

    async def simulate(self, chain: str, raw: bytes) -> dict[str, Any]:
        if not isinstance(raw, bytes) or not raw:
            raise SimulationDecodeError("there are no built bytes to simulate")
        support = support_for(chain)
        if support is None:
            raise SimulationDecodeError("the chain has no registered transaction support")
        url = self.urls.url_for(chain)
        if url is None:
            raise SimulationDecodeError("no RPC endpoint is configured for this chain")
        if support.family == "evm":
            return await self._evm(url, raw)
        if support.family == "svm":
            return await self._solana(url, raw)
        raise SimulationDecodeError("this chain family has no read-only simulation spec")

    async def _evm(self, url: str, raw: bytes) -> dict[str, Any]:
        call = evm_call_object(raw)
        gas_payload = check_jsonrpc_payload(await self.call.call(url, "eth_estimateGas", [call]))
        gas = require_hex_result(gas_payload)
        if int(gas, 16) <= 0:
            return {"ok": False, "error": SIMULATION_FAILED}
        call_payload = check_jsonrpc_payload(
            await self.call.call(url, "eth_call", [call, "latest"])
        )
        require_nonempty_hex_result(call_payload)
        return {"ok": True, "diagnostics": (f"eth_estimateGas={gas}",)}

    async def _solana(self, url: str, raw: bytes) -> dict[str, Any]:
        encoded = base64.b64encode(raw).decode("ascii")
        payload = check_jsonrpc_payload(
            await self.call.call(url, "simulateTransaction", [encoded, dict(_SOLANA_OPTIONS)])
        )
        # A real simulateTransaction answer nests the outcome under result.value:
        # {"result": {"context": {...}, "value": {"err": ..., "logs": [...]}}}. The flat
        # {"result": {"err": ...}} shape exists only in fakes, and reading it made a real
        # devnet answer undecodable (recorded in docs/evidence/testnet-rehearsal).
        result = payload["result"]
        if not isinstance(result, dict) or not isinstance(result.get("value"), dict):
            raise SimulationDecodeError("the simulation answer has no readable outcome")
        value = result["value"]
        if "err" not in value:
            raise SimulationDecodeError("the simulation answer has no readable outcome")
        if value["err"] is not None:
            return {"ok": False, "error": SIMULATION_FAILED}
        logs = value.get("logs", ())
        diagnostics = (
            tuple(item for item in logs if isinstance(item, str) and item)[:20]
            if isinstance(logs, list)
            else ()
        )
        return {"ok": True, "diagnostics": diagnostics}


__all__ = [
    "EnvironmentRpcUrlResolver",
    "HttpJsonRpcCall",
    "MappingRpcUrlResolver",
    "RpcSimulationTransport",
    "RpcUrlResolver",
    "JsonRpcCall",
    "check_jsonrpc_payload",
    "evm_call_object",
    "require_hex_result",
    "require_nonempty_hex_result",
]
