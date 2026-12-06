# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start-up guards that bind the configured mode to the endpoint it would reach.

Paper must never be pointed at a mainnet endpoint: a paper process that broadcasts by
accident is real money leaving the owner's wallet. The guard reads the execution mode and
the Solana RPC endpoint once, at start, and refuses the pair rather than relying on every
later call to remember the mode. It performs no I/O and starts nothing.

The live gate remains the other half: a live start still needs the signed record in
:mod:`ezchain_api.mode`. This module only refuses the combination that cannot be safe.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from ezchain_core.reason_codes import PAPER_MODE_MAINNET_ENDPOINT

MODE_ENV = "EZCHAIN_EXECUTION_MODE"
RPC_ENV = "SOLANA_RPC_URL"
MODES: tuple[str, ...] = ("paper", "live")
CLUSTERS: tuple[str, ...] = ("mainnet", "testnet", "devnet", "local", "custom", "unknown")
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})


class UnsafeEndpoint(ValueError):
    """The mode and the endpoint cannot be paired. ``code`` is a taxonomy reason."""

    code = PAPER_MODE_MAINNET_ENDPOINT


def endpoint_cluster(url: str) -> str:
    """Classify an RPC endpoint from its host name, without contacting it.

    A known network name is recognised from the host; a loopback host is ``local``; a
    remote host with no recognised name is ``custom`` and an empty or unparseable value is
    ``unknown``. Unknown is never treated as safe by the caller that needs a cluster.
    """
    value = url.strip()
    if not value:
        return "unknown"
    if "://" not in value:
        value = "//" + value
    try:
        host = urlsplit(value).hostname or ""
    except ValueError:
        return "unknown"
    if not host:
        return "unknown"
    lowered = host.lower()
    if "mainnet" in lowered:
        return "mainnet"
    if "devnet" in lowered:
        return "devnet"
    if "testnet" in lowered:
        return "testnet"
    if lowered in LOOPBACK_HOSTS:
        return "local"
    return "custom"


def assert_mode_endpoint(execution_mode: str, rpc_url: str) -> None:
    """Refuse paper with a mainnet endpoint, and an unknown mode.

    A paper process with an unrecognised or empty endpoint is not refused here: it may be
    a fixture or a local node, and the signing path has its own cluster binding. The pair
    that can only be a mistake is mainnet while the mode says paper.
    """
    if execution_mode not in MODES:
        raise UnsafeEndpoint("the execution mode must be paper or live")
    if execution_mode == "paper" and endpoint_cluster(rpc_url) == "mainnet":
        raise UnsafeEndpoint(
            "paper mode refuses a mainnet RPC endpoint: a broadcast would spend real funds"
        )


@dataclass(frozen=True)
class ExecutorStartup:
    """The pair an executor starts with, checked before anything is signed."""

    execution_mode: str
    rpc_url: str

    def __post_init__(self) -> None:
        assert_mode_endpoint(self.execution_mode, self.rpc_url)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ExecutorStartup:
        """Read the mode and endpoint from the environment and refuse a bad pair."""
        values = os.environ if environ is None else environ
        mode = values.get(MODE_ENV, "paper").strip().lower() or "paper"
        return cls(execution_mode=mode, rpc_url=values.get(RPC_ENV, ""))


__all__ = [
    "CLUSTERS",
    "LOOPBACK_HOSTS",
    "MODES",
    "MODE_ENV",
    "RPC_ENV",
    "ExecutorStartup",
    "UnsafeEndpoint",
    "assert_mode_endpoint",
    "endpoint_cluster",
]
