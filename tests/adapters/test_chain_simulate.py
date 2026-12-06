# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pre-broadcast simulation refuses failure, ambiguity and any change of chain or address.

Tests use built bytes from the registry builders and recorded, obviously-invalid response
shapes through an in-memory transport. No key, wallet, venue or funded address is involved;
a simulated success is checked to carry no money facts.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from ezchain_adapters.chains import (
    SimulationAddressMismatch,
    SimulationChainMismatch,
    SimulationDecodeError,
    SimulationError,
    simulator_for,
    support_for,
)
from ezchain_adapters.chains.chainbind import BINDING_MAGIC
from ezchain_core import ApprovedIntent
from ezchain_core.reason_codes import (
    SIMULATION_FAILED,
    TRANSACTION_CHAIN_MISMATCH,
    TRANSACTION_RECIPIENT_MISMATCH,
    TRANSACTION_UNDECODABLE,
)

# The five chains the design boards name: Solana plus four EVM chains.
BOARD_CHAINS = ("solana", "ethereum", "base", "bsc", "arbitrum")


def approved(chain: str) -> ApprovedIntent:
    return ApprovedIntent(
        chain=chain,
        cluster="testnet",
        mint="mint-test",
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient="recipient-test",
        program_id="program-test",
        idempotency_key="idem-chain-simulate-0001",
    )


class FakeTransport:
    """A recorded response, with no network and no key material."""

    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.calls: list[tuple[str, bytes]] = []

    async def simulate(self, chain: str, raw: bytes) -> dict[str, Any]:
        self.calls.append((chain, raw))
        return self.response


async def built_bytes(chain: str) -> bytes:
    support = support_for(chain)
    assert support is not None
    return await support.builder().prepare(approved(chain))


@pytest.mark.asyncio
@pytest.mark.parametrize("chain", BOARD_CHAINS)
async def test_board_chains_simulate_the_exact_built_bytes(chain: str) -> None:
    raw = await built_bytes(chain)
    transport = FakeTransport({"ok": True, "chain": chain, "diagnostics": ["accepted"]})
    simulator = simulator_for(chain, transport)
    assert simulator is not None
    result = await simulator.simulate(approved(chain), raw)
    assert result.chain == chain
    assert result.approved_digest == approved(chain).digest
    assert result.diagnostics == ("accepted",)
    assert transport.calls == [(chain, raw)]


@pytest.mark.asyncio
async def test_simulation_has_no_money_facts() -> None:
    chain = "ethereum"
    transport = FakeTransport({"ok": True, "amount": "999999", "price": "42"})
    simulator = simulator_for(chain, transport)
    assert simulator is not None
    result = await simulator.simulate(approved(chain), await built_bytes(chain))
    assert not hasattr(result, "amount")
    assert not hasattr(result, "price")
    assert result.diagnostics == ()


@pytest.mark.asyncio
@pytest.mark.parametrize("chain", BOARD_CHAINS)
async def test_failed_simulation_refuses_with_its_reason_code(chain: str) -> None:
    transport = FakeTransport({"ok": False, "error": "reverted"})
    simulator = simulator_for(chain, transport)
    assert simulator is not None
    with pytest.raises(SimulationError) as raised:
        await simulator.simulate(approved(chain), await built_bytes(chain))
    assert raised.value.code == SIMULATION_FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [{}, {"ok": "yes"}, {"ok": 1}, []])
async def test_ambiguous_response_refuses(response: object) -> None:
    transport = FakeTransport(response)  # type: ignore[arg-type]
    simulator = simulator_for("base", transport)
    assert simulator is not None
    with pytest.raises(SimulationDecodeError) as raised:
        await simulator.simulate(approved("base"), await built_bytes("base"))
    assert raised.value.code == TRANSACTION_UNDECODABLE


@pytest.mark.asyncio
async def test_chain_mismatch_refuses_before_a_wallet_is_asked() -> None:
    transport = FakeTransport({"ok": True, "chain": "solana"})
    simulator = simulator_for("base", transport)
    assert simulator is not None
    with pytest.raises(SimulationChainMismatch) as raised:
        await simulator.simulate(approved("base"), await built_bytes("base"))
    assert raised.value.code == TRANSACTION_CHAIN_MISMATCH
    assert transport.calls  # the call happened, but no success was returned to the caller


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("program_id", "another-program"),
        ("recipient", "another-recipient"),
    ],
)
async def test_address_mismatch_refuses(field: str, value: str) -> None:
    transport = FakeTransport({"ok": True, field: value})
    simulator = simulator_for("ethereum", transport)
    assert simulator is not None
    with pytest.raises(SimulationAddressMismatch) as raised:
        await simulator.simulate(approved("ethereum"), await built_bytes("ethereum"))
    assert raised.value.code == TRANSACTION_RECIPIENT_MISMATCH


@pytest.mark.asyncio
async def test_tampered_bytes_refuse_before_the_transport_is_called() -> None:
    raw = bytearray(await built_bytes("arbitrum"))
    start = raw.find(BINDING_MAGIC)
    assert start >= 0
    raw[start] ^= 0xFF  # corrupt the binding payload, not the opaque signature bytes
    transport = FakeTransport({"ok": True})
    simulator = simulator_for("arbitrum", transport)
    assert simulator is not None
    with pytest.raises(SimulationDecodeError):
        await simulator.simulate(approved("arbitrum"), bytes(raw))
    assert transport.calls == []


@pytest.mark.asyncio
async def test_bytes_for_another_approval_refuse() -> None:
    chain = "solana"
    other = replace(approved(chain), amount=Decimal("200"))
    transport = FakeTransport({"ok": True})
    simulator = simulator_for(chain, transport)
    assert simulator is not None
    with pytest.raises(SimulationDecodeError):
        await simulator.simulate(other, await built_bytes(chain))


def test_unregistered_chain_has_no_simulator() -> None:
    assert simulator_for("unknown-chain", FakeTransport({"ok": True})) is None
