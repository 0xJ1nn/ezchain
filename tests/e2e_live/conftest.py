# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixtures for the live test bench suites.

Suites that need a node skip with a reason when the bench is not running. The safety
gate itself has no such dependency and runs in the ordinary Python gate.
"""

from __future__ import annotations

import os
import urllib.request

import pytest
from tools.testbench.config import BenchConfig, load
from tools.testbench.processes import rpc


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "testbench: needs the local chains started by testbench:up")
    config.addinivalue_line("markers", "liveapi: needs the API and executor pointed at the bench")
    config.addinivalue_line("markers", "testnetkeys: needs owner-provided exchange test keys")


@pytest.fixture(scope="session")
def bench_config() -> BenchConfig:
    """The approved run, exported by `python3 -m tools.testbench up`."""
    if os.environ.get("EZCHAIN_TESTBENCH") != "1":
        pytest.skip("the test bench is not running (start it with: pnpm testbench:up)")
    return load()


@pytest.fixture(scope="session")
def api_base() -> str:
    """The API under test; missing or unhealthy is a skip, never a fake verdict."""
    url = os.environ.get("EZCHAIN_TESTBENCH_API_URL")
    if not url:
        pytest.skip("EZCHAIN_TESTBENCH_API_URL is not set")
    try:
        with urllib.request.urlopen(f"{url}/healthz", timeout=3) as response:
            if response.status != 200:
                pytest.skip(f"API health probe returned {response.status}")
    except OSError as exc:
        pytest.skip(f"API is not reachable: {exc}")
    return url


@pytest.fixture
def evm_rpc(bench_config: BenchConfig):
    """Return a factory for RPC URLs of forks that are actually up."""

    def factory(name: str) -> str:
        fork = next((item for item in bench_config.forks if item.name == name), None)
        if fork is None:
            pytest.skip(f"no endpoint configured for {name}")
        url = f"http://127.0.0.1:{fork.port}"
        try:
            chain = int(rpc(url, "eth_chainId", []), 16)
        except (OSError, RuntimeError, ValueError) as exc:
            pytest.skip(f"{name} fork is not running: {exc}")
        if chain != fork.chain_id:
            pytest.skip(f"{name} fork answers chain {chain}, expected {fork.chain_id}")
        return url

    return factory


@pytest.fixture
def solana_rpc(bench_config: BenchConfig) -> str:
    if bench_config.solana is None:
        pytest.skip("no Solana bench is pinned")
    url = f"http://127.0.0.1:{bench_config.solana.port}"
    try:
        rpc(url, "getHealth", [])
    except (OSError, RuntimeError, ValueError) as exc:
        pytest.skip(f"Solana validator is not running: {exc}")
    return url
