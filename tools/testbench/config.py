# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuration and the no-real-money gate for the local test bench.

Every bench run reads one pinned file.  The same values are checked here and exported to
the suites, so a suite cannot point at a chain that the gate never approved.  Fork URLs
are read-only sources for Anvil: this repository never sends a signed transaction to them.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

PINS_PATH = Path(__file__).with_name("pins.json")

EVM_CHAINS = {
    "ethereum": 1,
    "base": 8453,
    "bnb": 56,
    "arbitrum": 42161,
}
SOLANA_CHAIN = "solana-local"

# Public, credential-free JSON-RPC reads. A host outside this set needs an explicit
# override, which still has to pass every check below. No key or token is accepted in
# a URL: a URL with one is a credential the bench would have to hold and log.
READ_ONLY_RPC_HOSTS = frozenset(
    {
        "eth-mainnet.public.blastapi.io",
        "base-mainnet.public.blastapi.io",
        "bsc-mainnet.public.blastapi.io",
        "arbitrum-one.public.blastapi.io",
    }
)

# Endpoints that accept sends on Solana mainnet and write-specific EVM paths. These are
# refused even when they appear as a fork source: a bench must not learn to write there.
MAINNET_WRITE_HOSTS = frozenset(
    {
        "api.mainnet-beta.solana.com",
        "solana-mainnet.g.alchemy.com",
        "mainnet.helius-rpc.com",
    }
)
WRITE_PATH_MARKERS = ("/write", "/send", "/broadcast", "/submit")


class BenchConfigError(ValueError):
    """The bench was asked to start against something that can move real money."""


@dataclass(frozen=True)
class Fork:
    """One pinned EVM fork: chain, read endpoint and the height it is pinned to."""

    name: str
    chain_id: int
    rpc_url: str
    block: int
    port: int


@dataclass(frozen=True)
class SolanaBench:
    """A local validator and the accounts cloned into it."""

    port: int
    faucet_port: int
    signer_port: int
    clones: tuple[str, ...]


@dataclass(frozen=True)
class BenchConfig:
    """The approved shape of a run: forks, validator and test-agent settings."""

    forks: tuple[Fork, ...]
    solana: SolanaBench | None
    hold_ms: int
    test_repeat: int


def validate_endpoint(name: str, url: str, chain_id: int | None) -> list[str]:
    """Return every reason this endpoint is unsafe, or an empty list.

    A chain id outside the allow-list is refused even for a local URL, because a suite
    could otherwise be pointed at an unmodelled chain and still report a pass.
    """
    errors: list[str] = []
    if chain_id is not None and chain_id not in EVM_CHAINS.values():
        errors.append(f"{name}: chain id {chain_id} is outside the EVM allow-list")
    try:
        parts = urlsplit(url)
    except ValueError:
        return [f"{name}: malformed endpoint"]
    if not parts.scheme or not parts.hostname:
        return [f"{name}: endpoint has no scheme or host"]
    if parts.username or parts.password or parts.query or parts.fragment:
        errors.append(f"{name}: endpoint carries credentials or a token in its URL")
    if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
        errors.append(f"{name}: endpoint is not TLS")
    elif parts.scheme not in {"http", "https"}:
        errors.append(f"{name}: unsupported scheme {parts.scheme}")
    host = parts.hostname.lower()
    path = parts.path.lower()
    if host in MAINNET_WRITE_HOSTS:
        errors.append(f"{name}: {host} is a known mainnet write endpoint")
    if any(marker in path for marker in WRITE_PATH_MARKERS):
        errors.append(f"{name}: path {parts.path} is a write endpoint")
    if parts.scheme == "https" and host not in READ_ONLY_RPC_HOSTS:
        errors.append(f"{name}: {host} is not a declared read-only fork source")
    return errors


def _pins() -> dict[str, object]:
    with PINS_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if data.get("version") != 1:
        raise BenchConfigError(f"unsupported pin file version: {data.get('version')!r}")
    return data


def load(env: Mapping[str, str] | None = None) -> BenchConfig:
    """Build the approved run from pins and explicit environment overrides.

    Missing RPC endpoints are not an error: that chain is left out and the suites skip
    it with a reason. An unsafe endpoint or chain id is an error and stops the bench
    before a process starts.
    """
    environ = os.environ if env is None else env
    pins = _pins()
    evm_pins = pins["evm"]
    errors: list[str] = []
    forks: list[Fork] = []
    selected = environ.get("EZCHAIN_TESTBENCH_CHAINS")
    if selected is not None:
        names = [item.strip() for item in selected.split(",") if item.strip()]
        unknown = [name for name in names if name not in EVM_CHAINS]
        if unknown:
            raise BenchConfigError(f"unknown chains in EZCHAIN_TESTBENCH_CHAINS: {unknown}")
    else:
        names = list(EVM_CHAINS)
    for name in names:
        chain_id = EVM_CHAINS[name]
        pin = evm_pins.get(name)
        if pin is None:
            continue
        if pin["chain_id"] != chain_id:
            errors.append(f"{name}: pin chain id {pin['chain_id']} does not match {chain_id}")
        suffix = name.upper()
        url = environ.get(f"EZCHAIN_TESTBENCH_RPC_{suffix}", pin.get("rpc_url", ""))
        if not url:
            continue
        block = int(environ.get(f"EZCHAIN_TESTBENCH_BLOCK_{suffix}", pin["block"]))
        errors.extend(validate_endpoint(name, url, chain_id))
        forks.append(Fork(name, chain_id, url, block, int(pin["port"])))

    solana: SolanaBench | None = None
    solana_pin = pins.get("solana")
    if solana_pin:
        solana = SolanaBench(
            port=int(solana_pin["port"]),
            faucet_port=int(solana_pin["faucet_port"]),
            signer_port=int(solana_pin["signer_port"]),
            clones=tuple(solana_pin["clones"]),
        )
    if errors:
        raise BenchConfigError("; ".join(errors))
    return BenchConfig(
        forks=tuple(forks),
        solana=solana,
        hold_ms=int(pins["hold_ms"]),
        test_repeat=int(pins["test_repeat"]),
    )
