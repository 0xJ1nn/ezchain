"""Read-only JSON-RPC simulation transport for EVM and Solana.

:class:`ChainSimulator` owns the decision: it binds built bytes to an approval before any
network call and compares what comes back. This module is only the transport beneath it. It
asks a configured RPC for `eth_estimateGas` and `eth_call` on EVM chains and
`simulateTransaction` on Solana — all read-only, keyless calls. It never signs, never sends
a transaction and never turns a response into a balance, a price or a fill.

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

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                url,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )
            response.raise_for_status()
            payload = response.json()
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
        data = "0x" + raw.hex()
        gas_payload = check_jsonrpc_payload(
            await self.call.call(url, "eth_estimateGas", [{"data": data}])
        )
        gas = require_hex_result(gas_payload)
        if int(gas, 16) <= 0:
            return {"ok": False, "error": SIMULATION_FAILED}
        call_payload = check_jsonrpc_payload(
            await self.call.call(url, "eth_call", [{"data": data}, "latest"])
        )
        require_hex_result(call_payload)
        return {"ok": True, "diagnostics": (f"eth_estimateGas={gas}",)}

    async def _solana(self, url: str, raw: bytes) -> dict[str, Any]:
        encoded = base64.b64encode(raw).decode("ascii")
        payload = check_jsonrpc_payload(
            await self.call.call(url, "simulateTransaction", [encoded, dict(_SOLANA_OPTIONS)])
        )
        value = payload["result"]
        if not isinstance(value, dict) or "err" not in value:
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
    "require_hex_result",
]
