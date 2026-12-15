# SPDX-License-Identifier: AGPL-3.0-or-later
"""Data registry for chain-native transaction support.

The shared pipeline reads capabilities; it never branches on a chain name. This table is
the one place that maps a registry chain id to its decoder, builder and broadcast spec.
A chain id absent from the table is unsupported, never silently treated as a generic chain.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ezchain_core import ApprovedIntent, TransactionAdapter
from ezchain_core.reason_codes import TRANSACTION_BUILD_FAILED
from ezchain_core.trust import DecodedFields

from ..registry import BY_ID
from .broadcast import (
    BroadcastSpec,
    SignedBroadcastSpec,
    cosmos_spec,
    evm_spec,
    solana_spec,
    sui_spec,
    ton_spec,
)
from .cosmos import CosmosBuilder, decode_cosmos_transaction
from .evm import EvmBuilder, decode_evm_transaction
from .simulate import ChainSimulator, SimulationTransport
from .solana import SolanaBuilder, decode_solana_transaction
from .sui import SuiBuilder, decode_sui_transaction
from .ton import TonBuilder, decode_ton_transaction

Decode = Callable[[bytes], DecodedFields]


@dataclass(frozen=True)
class ChainTxSupport:
    """One chain family's decode/build/broadcast capabilities."""

    chain: str
    family: str
    builder: Callable[[], TransactionAdapter]
    decoder: Decode
    broadcast: Callable[[], BroadcastSpec | SignedBroadcastSpec] | None


_EVM_CHAINS = (
    "ethereum",
    "base",
    "arbitrum",
    "polygon",
    "bsc",
    "optimism",
    "avalanche",
    "blast",
    "mantle",
    "linea",
    "scroll",
    "zksync",
    "fantom",
    "cronos",
    "celo",
    "moonbeam",
    "metis",
)


def _support(
    chain: str,
    family: str,
    builder: Callable[[], TransactionAdapter],
    decoder: Decode,
    broadcast: Callable[[], BroadcastSpec | SignedBroadcastSpec] | None,
) -> ChainTxSupport:
    return ChainTxSupport(chain, family, builder, decoder, broadcast)


def _evm_builder(chain: str) -> Callable[[], TransactionAdapter]:
    """Bind each EVM chain to its real EIP-155 id, read from the chain registry."""
    meta = BY_ID.get(chain)
    if meta is None or meta.evm_chain_id is None:
        raise ValueError(f"{chain} has no registered EIP-155 chain id")
    chain_id = meta.evm_chain_id

    def factory() -> TransactionAdapter:
        return EvmBuilder(chain_id)

    return factory


SUPPORTED: dict[str, ChainTxSupport] = {
    "solana": _support("solana", "svm", SolanaBuilder, decode_solana_transaction, solana_spec),
    **{
        chain: _support(chain, "evm", _evm_builder(chain), decode_evm_transaction, evm_spec)
        for chain in _EVM_CHAINS
    },
    "ton": _support("ton", "tvm", TonBuilder, decode_ton_transaction, ton_spec),
    # Sui's reviewed request shape needs signed bytes plus the signer's public key; the
    # signed transport supplies that public key, never the adapter.
    "sui": _support("sui", "move", SuiBuilder, decode_sui_transaction, sui_spec),
    "osmosis": _support("osmosis", "cosmos", CosmosBuilder, decode_cosmos_transaction, cosmos_spec),
    "cosmos": _support("cosmos", "cosmos", CosmosBuilder, decode_cosmos_transaction, cosmos_spec),
}


def support_for(chain: str) -> ChainTxSupport | None:
    """The chain's capabilities, or ``None`` when no real adapter exists for it."""
    return SUPPORTED.get(chain)


class UnsupportedChainTransaction(RuntimeError):
    """No reviewed builder exists for this chain. ``code`` is the recorded reason.

    The message names the chain id only; it never echoes a key, an address or a payload.
    """

    code = TRANSACTION_BUILD_FAILED

    def __init__(self, chain: str) -> None:
        super().__init__(f"no reviewed transaction builder for {chain}")
        self.chain = chain


class RegistryTransactionAdapter:
    """The venue's ``TransactionAdapter``: one chain's reviewed builder, from this table.

    A venue names the chain it will settle on and gets exactly that chain's builder. An
    unregistered chain refuses with a typed code instead of falling back to a generic
    builder that could encode another chain's bytes under the right-looking approval.
    """

    def __init__(self, chain: str) -> None:
        self.chain = chain

    async def prepare(self, approved: ApprovedIntent) -> bytes:
        if approved.chain != self.chain:
            raise UnsupportedChainTransaction(approved.chain)
        support = support_for(self.chain)
        if support is None:
            raise UnsupportedChainTransaction(self.chain)
        return await support.builder().prepare(approved)


def venue_adapter(chain: str) -> TransactionAdapter:
    """The adapter a live venue injects for one chain, or a typed refusal at prepare."""
    return RegistryTransactionAdapter(chain)


def simulator_for(chain: str, transport: SimulationTransport) -> ChainSimulator | None:
    """The simulator for a supported chain, using that chain's own decoder.

    Simulation selection is the same registry lookup as building and broadcasting: an
    unregistered chain has no simulator, never a generic one that could read another
    chain's bytes as success.
    """
    support = support_for(chain)
    if support is None:
        return None
    return ChainSimulator(transport, support.decoder)


__all__ = [
    "SUPPORTED",
    "ChainTxSupport",
    "RegistryTransactionAdapter",
    "UnsupportedChainTransaction",
    "simulator_for",
    "support_for",
    "venue_adapter",
]
