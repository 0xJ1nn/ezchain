# SPDX-License-Identifier: AGPL-3.0-or-later
"""A local fork of Solana mainnet for rehearsing live orders with no real money.

``surfpool`` reads mainnet accounts when a transaction first needs them and runs every
transaction itself. It listens on loopback, and nothing sent to it is forwarded: the
public cluster is only ever read. Tokens on the fork are written with its own test calls.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from tools.testbench.processes import ToolMissing, rpc, wait_for

SURFPOOL_ENV = "EZCHAIN_SURFPOOL"
#: Read only. A public endpoint with no credential; the fork never writes to it.
DATASOURCE = "https://api.mainnet-beta.solana.com"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
#: Two ordinary slots. Faster slots would expire an order before it could be read back.
SLOT_MILLISECONDS = 400


@dataclass(frozen=True)
class Fork:
    """One running fork, reachable on loopback only."""

    url: str
    version: str

    def give_sol(self, address: str, lamports: int) -> None:
        rpc(self.url, "surfnet_setAccount", [address, {"lamports": lamports}], timeout=30)

    def give_tokens(self, address: str, mint: str, raw: int) -> None:
        rpc(
            self.url,
            "surfnet_setTokenAccount",
            [address, mint, {"amount": raw}, TOKEN_PROGRAM],
            timeout=30,
        )

    def height(self) -> int:
        return int(str(rpc(self.url, "getBlockHeight", [{"commitment": "finalized"}], timeout=30)))


def binary() -> str:
    """The fork program the operator installed, or a reason it cannot run."""
    path = os.environ.get(SURFPOOL_ENV) or shutil.which("surfpool")
    if not path or not os.access(path, os.X_OK):
        raise ToolMissing(f"surfpool is not installed; set {SURFPOOL_ENV} to its path")
    return path


def _ports(count: int) -> list[int]:
    probes = [socket.socket(socket.AF_INET, socket.SOCK_STREAM) for _ in range(count)]
    try:
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return [int(probe.getsockname()[1]) for probe in probes]
    finally:
        for probe in probes:
            probe.close()


@contextmanager
def running() -> Iterator[Fork]:
    """Start a fork in its own empty home and stop it on the way out."""
    program = binary()
    version = subprocess.run(  # noqa: S603 - the operator's own binary, no shell
        [program, "--version"], capture_output=True, text=True, check=True, timeout=20
    ).stdout.strip()
    port, ws_port, tpu_port = _ports(3)
    with tempfile.TemporaryDirectory(prefix="ezf-") as home, (Path(home) / "log").open("wb") as log:
        # The child gets no part of the caller's environment but PATH: no key, no proxy.
        process = subprocess.Popen(  # noqa: S603 - the operator's own binary, no shell
            [
                program, "start", "--host", "127.0.0.1", "--port", str(port),
                "--ws-port", str(ws_port), "--tpu-quic-port", str(tpu_port),
                "--rpc-url", DATASOURCE, "--slot-time", str(SLOT_MILLISECONDS),
                # The aggregator builds on a mainnet blockhash the fork never produced.
                "--skip-blockhash-check",
                "--no-tui", "--no-studio", "--no-deploy",
            ],
            cwd=home,
            env={"PATH": os.environ.get("PATH", ""), "HOME": home},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )  # fmt: skip
        try:
            url = f"http://127.0.0.1:{port}"
            wait_for(url, "getHealth", [], timeout=60)
            yield Fork(url, version)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


__all__ = ["DATASOURCE", "SURFPOOL_ENV", "Fork", "binary", "running"]
