# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bench must refuse real money before it starts any process."""

from __future__ import annotations

import pytest
from tools.testbench.bench import env_for
from tools.testbench.config import (
    EVM_CHAINS,
    BenchConfigError,
    load,
    validate_endpoint,
)


@pytest.mark.parametrize(
    ("url", "chain_id", "reason"),
    [
        ("https://api.mainnet-beta.solana.com", None, "known mainnet write endpoint"),
        ("https://ethereum-rpc.publicnode.com/v2/write", 1, "write endpoint"),
        ("https://user:token@ethereum-rpc.publicnode.com", 1, "credentials or a token"),
        ("http://example.com", 1, "not TLS"),
        ("https://rpc.ankr.com/polygon", 137, "outside the EVM allow-list"),
        ("https://unknown.example/rpc", 1, "not a declared read-only fork source"),
    ],
)
def test_unsafe_endpoints_are_refused(url: str, chain_id: int | None, reason: str) -> None:
    errors = validate_endpoint("ethereum", url, chain_id)
    assert any(reason in error for error in errors), errors


def test_pinned_fork_source_is_accepted() -> None:
    assert validate_endpoint("ethereum", "https://eth-mainnet.public.blastapi.io", 1) == []


def test_load_refuses_an_unsafe_override() -> None:
    env = {"EZCHAIN_TESTBENCH_RPC_ETHEREUM": "https://api.mainnet-beta.solana.com"}
    with pytest.raises(BenchConfigError, match="known mainnet write endpoint"):
        load(env)


def test_load_refuses_an_unknown_chain_in_the_pins(tmp_path, monkeypatch) -> None:
    pins = tmp_path / "pins.json"
    pins.write_text(
        '{"version": 1, "hold_ms": 650, "test_repeat": 3, '
        '"evm": {"ethereum": {"chain_id": 137, "block": 1, "port": 8545, '
        '"rpc_url": "https://ethereum-rpc.publicnode.com"}}}',
        encoding="utf-8",
    )
    monkeypatch.setattr("tools.testbench.config.PINS_PATH", pins)
    with pytest.raises(BenchConfigError, match="does not match 1"):
        load({})


def test_pins_are_fixed_blocks_and_the_documented_hold() -> None:
    config = load({})
    assert config.hold_ms == 650
    assert len(config.forks) == len(EVM_CHAINS)
    assert all(fork.block > 0 for fork in config.forks)


def test_exported_environment_never_contains_a_credential() -> None:
    config = load({})
    values = env_for(config)
    assert values["EZCHAIN_TESTBENCH"] == "1"
    assert all("@" not in value for value in values.values())
    for fork in config.forks:
        assert values[f"EZCHAIN_TESTBENCH_RPC_{fork.name.upper()}"].startswith("http://127.0.0.1:")
