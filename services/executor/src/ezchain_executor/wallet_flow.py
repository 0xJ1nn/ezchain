# SPDX-License-Identifier: AGPL-3.0-or-later
"""User-signed orders: prepare, simulate, verify, broadcast and journal.

On-chain custody belongs to the user's wallet, not to this process. The executor builds the
unsigned transaction from the approval, simulates it, and hands the bytes and a digest to
the web app. The wallet returns a signature over those exact bytes. Nothing here sees,
derives or holds a key: the returned signature is data, checked against the prepared bytes
and the approval before a venue sees it.

The money path is not forked. The venue supplies the only ``Fill``; the journal is built
with the same ``journal_from_fill`` the reference pipeline uses and appended through the
same sink. A signature that does not cover the simulated bytes refuses before broadcast,
and a venue receipt that does not echo the signed digest is never journaled.

Two identities are checked on the way in, because both arrive from a caller. The
``Order`` is bound to the approval the wallet signed — chain, token, idempotency key,
actor and side — so an approval for one asset cannot be spent booking another. And the
journal append is idempotent on the fill's group: a repeated ``complete()`` for the same
prepared bytes and signature replays the first booking instead of appending a second,
because a duplicated journal group is a duplicated position and a duplicated cash
movement (CONTRACT invariants 1 and 9).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ezchain_core import (
    CUSTODY_OWNER_MISMATCH,
    TRANSACTION_APPROVAL_MISMATCH,
    TRANSACTION_BUILD_FAILED,
    TRANSACTION_DIGEST_MISMATCH,
    TRANSACTION_IDEMPOTENCY_MISMATCH,
    TRANSACTION_MINT_MISMATCH,
    TRANSACTION_SIDE_MISMATCH,
    TRANSACTION_UNDECODABLE,
    ApprovedIntent,
    PreparedTransaction,
    SignedTransaction,
    TransactionAdapter,
    decode_transaction,
    journal_from_fill,
    verify_prepared_transaction,
    verify_signed_transaction,
)
from ezchain_core.execution import Fill, Journal, Order
from ezchain_core.reason_codes import SIMULATION_FAILED, TRANSACTION_CHAIN_MISMATCH

from .journal import JournalSink
from .kill_switch import KillSwitch


class WalletFlowRefused(RuntimeError):
    """A user-signed order stopped before a write. ``code`` is the recorded reason."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class WalletPrepared:
    """The exact bytes the wallet is asked to sign, and their identities."""

    raw: bytes
    payload_digest: str
    approval_digest: str
    chain: str
    approved: ApprovedIntent


@dataclass(frozen=True)
class WalletSignature:
    """A signature returned by a wallet, with no key material in it."""

    raw: bytes
    signature: bytes
    payload_digest: str
    approval_digest: str


@dataclass(frozen=True)
class WalletBroadcast:
    """The broadcast result and the journal built from the venue's receipt."""

    transaction_hash: str
    signed: SignedTransaction
    journal: Journal
    replayed: bool = False


@runtime_checkable
class WalletSigner(Protocol):
    """The web wallet, reached through an API round-trip; it never exposes a key."""

    async def sign(self, prepared: WalletPrepared) -> WalletSignature: ...


@runtime_checkable
class SimulationPort(Protocol):
    """Read-only pre-broadcast simulation; raises on any failure or ambiguity."""

    async def simulate(self, chain: str, raw: bytes) -> None: ...


@runtime_checkable
class BroadcastPort(Protocol):
    """Submit already-signed bytes and return the chain's transaction hash."""

    async def broadcast(self, chain: str, raw: bytes, signature: bytes) -> str: ...


@runtime_checkable
class VenueSubmitPort(Protocol):
    """The one venue submit that produces a receipt; no second accounting route."""

    async def __call__(self, order: Order, signed: SignedTransaction) -> Fill: ...


@runtime_checkable
class GroupAwareJournal(Protocol):
    """A sink that can say whether a journal group is already booked.

    Reconciliation already asks this before appending; the user-signed path asks it for
    the same reason. A sink that cannot answer is treated as "not booked", which is the
    only safe reading: a missing answer must not turn a fill into a replay.
    """

    def has_group(self, group_id: str) -> bool: ...


class UserSignedOrderFlow:
    """The two phases a web app drives for one user-signed order.

    ``prepare`` returns bytes to the wallet. ``complete`` accepts the wallet's signature,
    verifies it is a signature over the simulated approval, broadcasts it, and journals
    from the venue receipt. An order that does not complete leaves no journal and no claim.
    """

    def __init__(
        self,
        *,
        adapter: TransactionAdapter,
        simulation: SimulationPort,
        broadcast: BroadcastPort,
        venue_submit: VenueSubmitPort,
        sink: JournalSink,
        kill_switch: KillSwitch,
    ) -> None:
        self.adapter = adapter
        self.simulation = simulation
        self.broadcast = broadcast
        self.venue_submit = venue_submit
        self.sink = sink
        self.kill_switch = kill_switch

    async def prepare(self, approved: ApprovedIntent, chain: str) -> WalletPrepared:
        """Build, decode, bind, simulate and check the switch before asking the wallet."""
        try:
            raw = await self.adapter.prepare(approved)
        except Exception:  # noqa: BLE001 - a builder failure is a refusal, not a crash
            raise WalletFlowRefused(TRANSACTION_BUILD_FAILED) from None
        try:
            prepared: PreparedTransaction = decode_transaction(raw)
        except ValueError as exc:
            raise WalletFlowRefused(getattr(exc, "code", TRANSACTION_UNDECODABLE)) from None
        code = verify_prepared_transaction(prepared, approved)
        if code is not None:
            raise WalletFlowRefused(code)
        try:
            await self.simulation.simulate(chain, raw)
        except Exception as exc:  # noqa: BLE001 - an unknown simulation result is not success
            raise WalletFlowRefused(getattr(exc, "code", SIMULATION_FAILED)) from None
        self.kill_switch.check()  # raises the typed refusal when armed or unreadable
        return WalletPrepared(
            raw=raw,
            payload_digest=prepared.payload_digest,
            approval_digest=approved.digest,
            chain=chain,
            approved=approved,
        )

    async def complete(
        self, prepared: WalletPrepared, wallet_signature: WalletSignature, order: Order
    ) -> WalletBroadcast:
        """Verify the wallet's signature, broadcast it, then journal the venue receipt."""
        if wallet_signature.raw != prepared.raw:
            raise WalletFlowRefused(TRANSACTION_DIGEST_MISMATCH)
        if wallet_signature.approval_digest != prepared.approval_digest:
            raise WalletFlowRefused(TRANSACTION_APPROVAL_MISMATCH)
        signed = SignedTransaction(
            raw=wallet_signature.raw,
            signature=wallet_signature.signature,
            approved=prepared.approved,
            payload_digest=wallet_signature.payload_digest,
        )
        original = PreparedTransaction(
            raw=prepared.raw, payload=decode_transaction(prepared.raw).payload
        )
        code = verify_signed_transaction(signed, original, prepared.approved)
        if code is not None:
            raise WalletFlowRefused(code)

        # The `Order` names the book the fill will be journaled to, and it arrives from
        # the caller. A mismatched order would book an approval for one asset against
        # another, so every field the journal reads is checked against the approval the
        # wallet actually signed, before anything is sent.
        self._require_bound_order(prepared.approved, order)

        # The last kill-switch read sits immediately before broadcast, with no await after
        # it, so an arm cannot land between the check and the venue call.
        self.kill_switch.check()
        tx_hash = await self.broadcast.broadcast(prepared.chain, signed.raw, signed.signature)
        if not tx_hash:
            raise WalletFlowRefused("VENUE_ERROR")

        fill: Fill = await self.venue_submit(order, signed)
        if not fill.bookable or fill.transaction_digest != signed.payload_digest:
            raise WalletFlowRefused(TRANSACTION_DIGEST_MISMATCH)
        journal = journal_from_fill(fill, chain=order.chain, token_address=order.token_address)
        # A repeated `complete()` for the same prepared bytes and signature is a replay,
        # not a second fill: appending again would duplicate a position and a cash
        # movement. The group id is bound to the fill this flow just received from the
        # venue, so a replay can only answer for that same group.
        if isinstance(self.sink, GroupAwareJournal) and self.sink.has_group(journal.group_id):
            return WalletBroadcast(
                transaction_hash=tx_hash, signed=signed, journal=journal, replayed=True
            )
        self.sink.append(journal)
        return WalletBroadcast(transaction_hash=tx_hash, signed=signed, journal=journal)

    @staticmethod
    def _require_bound_order(approved: ApprovedIntent, order: Order) -> None:
        """Refuse an order that does not name the asset and owner the approval did."""
        if order.chain != approved.chain:
            raise WalletFlowRefused(TRANSACTION_CHAIN_MISMATCH)
        if order.token_address != approved.mint:
            raise WalletFlowRefused(TRANSACTION_MINT_MISMATCH)
        if order.idempotency_key != approved.idempotency_key:
            raise WalletFlowRefused(TRANSACTION_IDEMPOTENCY_MISMATCH)
        if order.side != approved.side:
            raise WalletFlowRefused(TRANSACTION_SIDE_MISMATCH)
        if approved.actor is not None and order.actor != approved.actor:
            raise WalletFlowRefused(CUSTODY_OWNER_MISMATCH)
