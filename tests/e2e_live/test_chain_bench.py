# SPDX-License-Identifier: AGPL-3.0-or-later
"""The local chains behave like the real ones with published test money."""

from __future__ import annotations

import json
import os
import time
import urllib.request

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from tools.testbench.bench import TEST_ACCOUNT
from tools.testbench.config import BenchConfig
from tools.testbench.processes import rpc
from tools.testbench.signer import b58decode, b58encode

pytestmark = pytest.mark.testbench


def test_each_fork_is_at_its_pinned_chain_and_height(bench_config: BenchConfig, evm_rpc) -> None:
    for fork in bench_config.forks:
        url = evm_rpc(fork.name)
        assert int(rpc(url, "eth_chainId", []), 16) == fork.chain_id
        assert int(rpc(url, "eth_blockNumber", []), 16) >= fork.block


def test_the_published_dev_account_is_funded(evm_rpc) -> None:
    url = evm_rpc("ethereum")
    assert int(rpc(url, "eth_getBalance", [TEST_ACCOUNT, "latest"]), 16) > 0


def test_an_impersonated_account_moves_fake_native_value(evm_rpc) -> None:
    url = evm_rpc("ethereum")
    holder = "0x1111111111111111111111111111111111111111"
    amount = 10**15
    rpc(url, "anvil_impersonateAccount", [holder])
    rpc(url, "anvil_setBalance", [holder, hex(10**18)])
    try:
        before = int(rpc(url, "eth_getBalance", [holder, "latest"]), 16)
        digest = rpc(
            url,
            "eth_sendTransaction",
            [
                {
                    "from": holder,
                    "to": TEST_ACCOUNT,
                    "value": hex(amount),
                    "gas": "0x52080",
                    "gasPrice": "0x3b9aca00",
                }
            ],
        )
        receipt = None
        for _ in range(20):
            receipt = rpc(url, "eth_getTransactionReceipt", [digest])
            if receipt:
                break
            time.sleep(0.25)
        after = int(rpc(url, "eth_getBalance", [holder, "latest"]), 16)
    finally:
        rpc(url, "anvil_stopImpersonatingAccount", [holder])
    assert receipt and receipt["status"] == "0x1"
    assert before - after >= amount


def test_the_solana_validator_answers_and_funds_the_test_wallet(solana_rpc: str) -> None:
    signer = os.environ.get("EZCHAIN_TESTBENCH_SIGNER")
    if not signer:
        pytest.skip("the bench signer is not exported")
    body = json.dumps({"transaction": "1"}).encode()
    request = urllib.request.Request(
        f"{signer}/sign",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        keys = json.load(response)
    public_key = keys["public_key"]
    balance = int(rpc(solana_rpc, "getBalance", [public_key])["value"])
    assert balance > 0, "the bench must fund the test wallet before the suites start"


def test_the_wallet_stub_signature_verifies(solana_rpc: str) -> None:
    signer = os.environ.get("EZCHAIN_TESTBENCH_SIGNER")
    if not signer:
        pytest.skip("the bench signer is not exported")
    message = b"ezchain-testbench-vector"
    body = json.dumps({"transaction": b58encode(message)}).encode()
    request = urllib.request.Request(
        f"{signer}/sign",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        signed = json.load(response)
    Ed25519PublicKey.from_public_bytes(b58decode(signed["public_key"])).verify(
        b58decode(signed["signature"]), message
    )
