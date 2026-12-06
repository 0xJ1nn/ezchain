# SPDX-License-Identifier: AGPL-3.0-or-later
"""The deployment's read-only chain RPC seam, composed once from validated settings.

Every chain-side reconciliation reads through here: one endpoint per chain from
configuration (never a bundled public URL), one JSON-RPC caller, and a family capability
lookup so no code branches on a chain name. A chain with no configured endpoint is simply
absent from the reader map: its claims stay pending and its balances stay unverified,
which is the documented unknown, never zero.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import httpx

from ezchain_adapters.chains.balances import RpcChainBalanceReader
from ezchain_adapters.chains.registry import support_for
from ezchain_adapters.chains.rpc_simulate import HttpJsonRpcCall, MappingRpcUrlResolver
from ezchain_adapters.chains.status import (
    ChainStatusReader,
    StatusSpec,
    cosmos_status_spec,
    evm_status_spec,
    solana_status_spec,
    sui_status_spec,
)

from ..config import Settings

# A chain family is a capability, not a name: each family has one documented status
# request shape. TON's read needs an account address this seam does not carry, so it has
# no entry and is reported unknown rather than guessed.
_STATUS_SPECS: dict[str, Callable[[], StatusSpec]] = {
    "svm": solana_status_spec,
    "evm": evm_status_spec,
    "move": sui_status_spec,
    "cosmos": cosmos_status_spec,
}


@dataclass
class ChainRpc:
    """Read-only RPC readers built from the deployment's per-chain endpoints."""

    urls: MappingRpcUrlResolver
    call: HttpJsonRpcCall
    client: httpx.AsyncClient

    @classmethod
    def from_settings(cls, settings: Settings) -> ChainRpc | None:
        """The configured seam, or ``None`` when no endpoint is set (the inert end)."""
        urls = {
            chain: url.strip()
            for chain, url in settings.chain_rpc_urls.items()
            if chain.strip() and isinstance(url, str) and url.strip()
        }
        if not urls:
            return None
        return cls(
            urls=MappingRpcUrlResolver(urls),
            call=HttpJsonRpcCall(),
            client=httpx.AsyncClient(),
        )

    def status_readers(self) -> dict[str, ChainStatusReader]:
        """One status reader per configured chain that has a documented read shape."""
        readers: dict[str, ChainStatusReader] = {}
        for chain in self.urls.urls:
            support = support_for(chain)
            if support is None:
                continue
            spec = _STATUS_SPECS.get(support.family)
            url = self.urls.url_for(chain)
            if spec is None or url is None:
                continue
            readers[chain] = ChainStatusReader(
                chain=chain, spec=spec(), rpc_url=url, client=self.client
            )
        return readers

    def balance_readers(self) -> dict[str, RpcChainBalanceReader]:
        """One balance capability per configured chain, sharing the endpoint map.

        The reader resolves the chain it is asked about through the same registry, so
        one object serves every entry; a family with no balance shape answers unknown.
        """
        reader = RpcChainBalanceReader(urls=self.urls, call=self.call)
        return {chain: reader for chain in self.urls.urls}

    async def aclose(self) -> None:
        await self.client.aclose()


__all__ = ["ChainRpc"]
