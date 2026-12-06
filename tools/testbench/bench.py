# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start and stop the local chains; no endpoint here can hold real funds."""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import BenchConfig, Fork
from .processes import (
    ProcessHandle,
    ToolMissing,
    port_open,
    require_tool,
    rpc,
    start,
    state_dir,
    stop,
    wait_for,
)
from .signer import b58encode, load_key

# Anvil's first default account. It is a published test vector, not a user key.
TEST_ACCOUNT = "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
TEST_MNEMONIC = "test test test test test test test test test test test junk"
TEST_BALANCE_WEI = hex(1000 * 10**18)


@dataclass(frozen=True)
class StartedBench:
    """Everything a suite needs to address a running bench."""

    config: BenchConfig
    evm: dict[str, str]
    solana: str | None


def rpc_url(fork: Fork) -> str:
    return f"http://127.0.0.1:{fork.port}"


def start_evm(fork: Fork) -> ProcessHandle:
    """Start a pinned Anvil fork and fund the published test account."""
    tool = require_tool("anvil")
    if port_open(fork.port):
        raise RuntimeError(f"{fork.name}: port {fork.port} is already in use")
    command = [
        tool,
        "--fork-url",
        fork.rpc_url,
        "--fork-block-number",
        str(fork.block),
        "--chain-id",
        str(fork.chain_id),
        "--port",
        str(fork.port),
        "--host",
        "127.0.0.1",
        "--mnemonic",
        TEST_MNEMONIC,
        "--balance",
        str(1000),
    ]
    handle = start(f"evm-{fork.name}", command)
    url = rpc_url(fork)
    try:
        wait_for(url, "eth_chainId", [])
        height = int(rpc(url, "eth_blockNumber", []), 16)
        if height < fork.block:
            raise RuntimeError(f"{fork.name}: forked at {height}, expected at least {fork.block}")
        rpc(url, "anvil_setBalance", [TEST_ACCOUNT, TEST_BALANCE_WEI])
    except Exception:
        stop(handle)
        raise
    return handle


def fund_token(
    url: str,
    token: str,
    holder: str,
    recipient: str,
    amount_wei: int,
) -> str:
    """Move an ERC-20 balance from a cloned holder by impersonation, with fake money."""
    rpc(url, "anvil_impersonateAccount", [holder])
    try:
        data = "0xa9059cbb" + recipient[2:].rjust(64, "0") + format(amount_wei, "064x")
        return str(
            rpc(
                url,
                "eth_sendTransaction",
                [{"from": holder, "to": token, "data": data, "gas": "0x5208"}],
            )
        )
    finally:
        rpc(url, "anvil_stopImpersonatingAccount", [holder])


def start_solana(config: BenchConfig) -> ProcessHandle:
    """Start a validator with a per-run identity and the pinned program clones."""
    if config.solana is None:
        raise RuntimeError("no Solana bench is pinned")
    validator = require_tool("solana-test-validator")
    keygen = require_tool("solana-keygen")
    node = config.solana
    if port_open(node.port):
        raise RuntimeError(f"solana: port {node.port} is already in use")
    identity = state_dir() / "validator-identity.json"
    if identity.exists():
        identity.unlink()
    subprocess.run(
        [keygen, "new", "--no-bip39-passphrase", "--force", "--silent", "--outfile", str(identity)],
        check=True,
    )
    command = [
        validator,
        "--reset",
        "--ledger",
        str(state_dir() / "solana-ledger"),
        "--rpc-port",
        str(node.port),
        "--faucet-port",
        str(node.faucet_port),
        "--bind-address",
        "127.0.0.1",
        # Cloning is a read from the public cluster; the validator itself is local.
        "--url",
        "https://api.mainnet-beta.solana.com",
    ]
    for account in node.clones:
        command.extend(["--clone", account])
    handle = start("solana-local", command)
    try:
        url = f"http://127.0.0.1:{node.port}"
        wait_for(url, "getHealth", [])
        public_key = b58encode(load_key(str(identity)).public_key().public_bytes_raw())
        # The validator answers getHealth before the faucet can land a transaction,
        # and its per-request cap is 1 SOL. Wait for a produced slot, then retry the
        # airdrop rather than mistaking an early signature for funded money.
        for _ in range(120):
            if int(rpc(url, "getSlot", [])) >= 2:
                break
            time.sleep(0.25)
        funded = False
        for _ in range(4):
            rpc(url, "requestAirdrop", [public_key, 10**9])
            for _ in range(40):
                lamports = int(rpc(url, "getBalance", [public_key])["value"])
                if lamports >= 10**9:
                    funded = True
                    break
                time.sleep(0.25)
            if funded:
                break
        if not funded:
            raise RuntimeError("the test wallet did not receive its test SOL")
        start(
            "solana-signer",
            [
                sys.executable,
                "-m",
                "tools.testbench.signer",
                "--key",
                str(identity),
                "--port",
                str(node.signer_port),
            ],
        )
        wait_for_signer(f"http://127.0.0.1:{node.signer_port}")
    except Exception:
        stop(handle)
        raise
    return handle


def wait_for_signer(url: str, timeout: float = 20.0) -> None:
    """Wait for the local signer to answer, using an empty transaction sentinel."""
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        request = urllib.request.Request(
            f"{url}/sign",
            data=b'{"transaction":"1"}',
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError) as exc:
            last = exc
            time.sleep(0.2)
    raise RuntimeError(f"solana signer did not start: {last}")


def status(config: BenchConfig) -> dict[str, object]:
    """Report which pinned nodes answer, without starting anything."""
    evm: dict[str, bool] = {}
    for fork in config.forks:
        url = rpc_url(fork)
        up = False
        if port_open(fork.port):
            try:
                up = int(rpc(url, "eth_chainId", []), 16) == fork.chain_id
            except (OSError, RuntimeError, ValueError):
                up = False
        evm[fork.name] = up
    solana_up = False
    if config.solana is not None and port_open(config.solana.port):
        try:
            rpc(f"http://127.0.0.1:{config.solana.port}", "getHealth", [])
            solana_up = True
        except (OSError, RuntimeError, ValueError):
            pass
    return {"evm": evm, "solana": solana_up}


def env_for(config: BenchConfig) -> dict[str, str]:
    """Export the approved endpoints and pins to the suites."""
    values = {
        "EZCHAIN_TESTBENCH": "1",
        "EZCHAIN_TESTBENCH_HOLD_MS": str(config.hold_ms),
        "EZCHAIN_TESTBENCH_REPEAT": str(config.test_repeat),
    }
    for fork in config.forks:
        suffix = fork.name.upper()
        values[f"EZCHAIN_TESTBENCH_RPC_{suffix}"] = rpc_url(fork)
        values[f"EZCHAIN_TESTBENCH_CHAIN_{suffix}"] = str(fork.chain_id)
        values[f"EZCHAIN_TESTBENCH_BLOCK_{suffix}"] = str(fork.block)
    if config.solana is not None:
        values["EZCHAIN_TESTBENCH_SOLANA"] = f"http://127.0.0.1:{config.solana.port}"
        values["EZCHAIN_TESTBENCH_SOLANA_CLONES"] = json.dumps(config.solana.clones)
        values["EZCHAIN_TESTBENCH_SIGNER"] = f"http://127.0.0.1:{config.solana.signer_port}"
    return values


__all__ = [
    "TEST_ACCOUNT",
    "TEST_MNEMONIC",
    "StartedBench",
    "ToolMissing",
    "env_for",
    "fund_token",
    "rpc_url",
    "start_evm",
    "start_solana",
    "status",
]
