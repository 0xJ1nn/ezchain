# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pre-broadcast simulation of a built unsigned transaction.

A transaction is simulated before it is offered to a wallet or sent to a venue. Simulation
is read-only and keyless: it asks the chain what would happen, never signs and never holds
a key. The result proves only that the built bytes could execute; it carries no executed
amount, price or fee and is never a ``Fill``.

Three things refuse here. A failed simulation refuses, because a transaction the chain
would revert is not one a user should be asked to sign. An ambiguous response refuses,
because a number or an address we cannot read is unknown and unknown is never success.
A result whose chain or address differs from the approval refuses, because the built bytes
would commit the wallet to a different trade than the one it approved. Each refusal has a
reason code from the one taxonomy, so it is tested and translated like any other refusal.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from ezchain_core import ApprovedIntent
from ezchain_core.reason_codes import (
    SIMULATION_FAILED,
    TRANSACTION_CHAIN_MISMATCH,
    TRANSACTION_RECIPIENT_MISMATCH,
    TRANSACTION_UNDECODABLE,
)
from ezchain_core.trust import DecodedFields, Intent, decode_and_bind

from .chainbind import ChainBindingDecodeError


class SimulationError(ValueError):
    """The chain would not execute the built transaction as approved."""

    code = SIMULATION_FAILED


class SimulationDecodeError(SimulationError):
    """The simulation response is not one unambiguous result this boundary can read."""

    code = TRANSACTION_UNDECODABLE


class SimulationChainMismatch(SimulationError):
    """The simulated chain is not the approved chain."""

    code = TRANSACTION_CHAIN_MISMATCH


class SimulationAddressMismatch(SimulationError):
    """The simulated program or recipient is not the approved one."""

    code = TRANSACTION_RECIPIENT_MISMATCH


@dataclass(frozen=True)
class SimulationResult:
    """An unambiguous successful simulation, with no money facts in it.

    The only positive fact is that the built bytes were accepted for execution on the
    approved chain against the approved addresses. Chain-specific diagnostics stay as
    opaque strings; nothing here becomes a balance, a price, a fee or a ledger number.
    """

    chain: str
    approved_digest: str
    diagnostics: tuple[str, ...] = ()


class SimulationTransport(Protocol):
    """A chain's read-only simulation call, supplied by the caller.

    The transport is a port, not a chain name: a wallet RPC, an executor-side HTTP client
    or a recorded test response all satisfy it. It receives the chain id and the exact
    built bytes and returns the chain's response as a mapping.
    """

    async def simulate(self, chain: str, raw: bytes) -> dict[str, Any]: ...


class ChainSimulator:
    """Binds built bytes to an approval, simulates them, and checks the result.

    The decoder comes from the chain registry, so selection stays data-driven and this
    class contains no chain-name branch. The approval is the only source of the fields
    compared: a changed program, recipient or chain is a refusal, never a best effort.
    """

    def __init__(
        self, transport: SimulationTransport, decoder: Callable[[bytes], DecodedFields]
    ) -> None:
        self.transport = transport
        self.decoder = decoder

    async def simulate(self, approved: ApprovedIntent, raw: bytes) -> SimulationResult:
        """Return a successful simulation, or raise a typed refusal before any signing."""
        if not isinstance(raw, bytes) or not raw:
            raise SimulationDecodeError("there are no built bytes to simulate")

        # The bytes a venue built must first be the approval, before any RPC is trusted.
        try:
            fields = self.decoder(raw)
        except ValueError as exc:
            raise SimulationDecodeError(str(exc)) from None
        intent = Intent.from_mapping(
            {
                "chain": approved.chain,
                "cluster": approved.cluster,
                "mint": approved.mint,
                "side": approved.side,
                "amount": approved.amount,
                "minimum_output": approved.min_out,
                "recipient": approved.recipient,
                "program_id": approved.program_id,
                "idempotency_key": approved.idempotency_key,
            }
        )
        try:
            bound = decode_and_bind(intent, fields=fields)
        except (ValueError, ChainBindingDecodeError) as exc:
            raise SimulationDecodeError(str(exc)) from None

        response = await self.transport.simulate(approved.chain, raw)
        return self._check(approved, response, bound)

    def _check(
        self,
        approved: ApprovedIntent,
        response: dict[str, Any],
        bound: DecodedFields,
    ) -> SimulationResult:
        """Read one unambiguous result and compare its addresses with the approval."""
        if not isinstance(response, dict):
            raise SimulationDecodeError("the simulation response is not an object")

        if "ok" not in response or not isinstance(response["ok"], bool):
            raise SimulationDecodeError("the simulation response has no clear outcome")
        if not response["ok"]:
            detail = response.get("error")
            reason = detail if isinstance(detail, str) and detail else "the chain refused execution"
            raise SimulationError(reason)

        # A chain that echoes a different chain or address is not simulating this trade.
        observed_chain = response.get("chain")
        if observed_chain is not None:
            if not isinstance(observed_chain, str) or not observed_chain:
                raise SimulationDecodeError("the simulated chain is not readable text")
            if observed_chain != approved.chain:
                raise SimulationChainMismatch("the simulation ran on another chain")

        for name, expected, error in (
            ("program_id", approved.program_id, SimulationAddressMismatch),
            ("recipient", approved.recipient, SimulationAddressMismatch),
        ):
            observed = response.get(name)
            if observed is not None:
                if not isinstance(observed, str) or not observed:
                    raise SimulationDecodeError(f"the simulated {name} is not readable text")
                if observed != expected:
                    raise error(f"the simulation used another {name}")

        # The bound bytes are the authority for every other field; the response only adds
        # opaque diagnostics, which are strings and never money facts.
        diagnostics = tuple(
            item for item in response.get("diagnostics", ()) if isinstance(item, str) and item
        )
        return SimulationResult(
            chain=bound.chain,
            approved_digest=approved.digest,
            diagnostics=diagnostics,
        )


__all__ = [
    "ChainSimulator",
    "SimulationAddressMismatch",
    "SimulationChainMismatch",
    "SimulationDecodeError",
    "SimulationError",
    "SimulationResult",
    "SimulationTransport",
]
