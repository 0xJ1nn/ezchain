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
booking is idempotent on the *answer*: a repeat of the same signature or the same confirmed
transaction hash replays the first booking instead of reaching the broadcast or the venue
again, while a different answer for an order already booked is refused as a conflict,
because a duplicated transaction is a duplicated cash movement (CONTRACT invariants 1
and 9). The journal sink's group check backs the in-process record, so a restart or a
second worker that no longer holds the booking still cannot append the same group twice.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, replace
from typing import Protocol, runtime_checkable

from ezchain_core import (
    CUSTODY_OWNER_MISMATCH,
    TRANSACTION_APPROVAL_MISMATCH,
    TRANSACTION_BUILD_FAILED,
    TRANSACTION_DIGEST_MISMATCH,
    TRANSACTION_IDEMPOTENCY_MISMATCH,
    TRANSACTION_MINT_MISMATCH,
    TRANSACTION_SIDE_MISMATCH,
    TRANSACTION_SIGN_FAILED,
    TRANSACTION_UNDECODABLE,
    ApprovedIntent,
    PreparedTransaction,
    SignedTransaction,
    TransactionAdapter,
    decode_transaction,
    journal_from_fill,
    utcnow,
    verify_prepared_transaction,
    verify_signed_transaction,
)
from ezchain_core.execution import Fill, Journal, Order
from ezchain_core.reason_codes import (
    SIMULATION_FAILED,
    TRANSACTION_CHAIN_MISMATCH,
    TRANSACTION_WALLET_IN_FLIGHT,
)

from .journal import JournalSink
from .kill_switch import KillSwitch
from .outbox import RefusalLog, RefusedOrder

logger = logging.getLogger(__name__)


class WalletFlowRefused(RuntimeError):
    """A user-signed order stopped before a write. ``code`` is the recorded reason."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class WalletPrepared:
    """The exact bytes the wallet is asked to sign, and their identities.

    ``wallet_transaction`` is present only for a chain whose wallets sign and broadcast
    themselves (EIP-1193 ``eth_sendTransaction``): it is the transaction object the
    executor built from the same approved bytes, and the wallet returns a hash instead of
    a signature. Solana leaves it ``None`` and stays sign-then-submit.
    """

    raw: bytes
    payload_digest: str
    approval_digest: str
    chain: str
    approved: ApprovedIntent
    wallet_transaction: WalletTransaction | None = None


@dataclass(frozen=True)
class WalletTransaction:
    """The transaction object a browser wallet signs and sends itself.

    No key and no signature: the wallet owns both. ``value`` is a decimal string of the
    base unit (wei on EVM), ``data`` is the router calldata, and both are compared with the
    confirmed on-chain transaction before the journal books anything.
    """

    to: str
    value: str
    data: str
    chain_id: int
    gas: str | None = None
    max_fee_per_gas: str | None = None
    max_priority_fee_per_gas: str | None = None
    nonce: int | None = None


@dataclass(frozen=True)
class OnChainTransaction:
    """What the chain reports for a transaction the wallet broadcast."""

    sender: str
    to: str
    value: str
    data: str
    confirmed: bool


@dataclass(frozen=True)
class WalletBroadcastProof:
    """The identifier set for a wallet-broadcast order; no signature exists to carry."""

    transaction_hash: str
    payload_digest: str
    approval_digest: str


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
    signed: SignedTransaction | WalletBroadcastProof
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
class WalletBroadcastAdapter(Protocol):
    """An adapter whose chain wants the wallet to sign and send the transaction.

    The adapter translates the approved transaction into the object a browser wallet
    accepts. ``prepare`` still returns the executor's bytes, which are what the approval
    and the digests are bound to; the object may only describe the same trade.
    """

    def wallet_transaction(self, approved: ApprovedIntent, raw: bytes) -> WalletTransaction: ...


@runtime_checkable
class ChainTransactionReader(Protocol):
    """Read back a transaction the user's wallet broadcast, for verification.

    The read must return what the chain actually holds, not what the caller claims:
    the executor compares ``sender``/``to``/``value``/``data`` with the transaction it
    built and refuses a mismatch before the journal books the fill.
    """

    async def read(self, chain: str, transaction_hash: str) -> OnChainTransaction: ...


@runtime_checkable
class VenueSubmitPort(Protocol):
    """The one venue submit that produces a receipt; no second accounting route."""

    async def __call__(
        self, order: Order, signed: SignedTransaction | WalletBroadcastProof
    ) -> Fill: ...


@runtime_checkable
class GroupAwareJournal(Protocol):
    """A sink that can say whether a journal group is already booked.

    Reconciliation already asks this before appending; the user-signed path asks it for
    the same reason. A sink that cannot answer is treated as "not booked", which is the
    only safe reading: a missing answer must not turn a fill into a replay.
    """

    def has_group(self, group_id: str) -> bool: ...


def _signed_identity(signature: bytes, payload_digest: str) -> str:
    """The answer that identifies a signed broadcast: its signature and signed payload."""
    return hashlib.sha256(signature + payload_digest.encode("utf-8")).hexdigest()


def _hash_identity(transaction_hash: str) -> str:
    """The answer that identifies a wallet-broadcast order: the confirmed hash."""
    return f"hash:{transaction_hash.lower()}"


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
        chain_transactions: ChainTransactionReader | None = None,
        refusals: RefusalLog | None = None,
    ) -> None:
        self.adapter = adapter
        self.simulation = simulation
        self.broadcast = broadcast
        self.venue_submit = venue_submit
        self.sink = sink
        self.kill_switch = kill_switch
        self.chain_transactions = chain_transactions
        # Durable evidence of a pre-broadcast refusal. Optional so a caller that keeps
        # its own record (the API's status store) is not forced to configure one.
        self.refusals = refusals
        # The booking made by this process, keyed by order id: the answer it was made
        # under, and the result to replay. A repeat of the same answer is answered here,
        # before the broadcast or the venue is reached again.
        self._booked: dict[str, tuple[str, WalletBroadcast]] = {}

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
        wallet_transaction: WalletTransaction | None = None
        if isinstance(self.adapter, WalletBroadcastAdapter):
            try:
                wallet_transaction = self.adapter.wallet_transaction(approved, raw)
            except Exception:  # noqa: BLE001 - an unbuildable request must not reach a wallet
                raise WalletFlowRefused(TRANSACTION_BUILD_FAILED) from None
        try:
            await self.simulation.simulate(chain, raw)
        except Exception as exc:  # noqa: BLE001 - an unknown simulation result is not success
            code = getattr(exc, "code", None) or SIMULATION_FAILED
            self._record_refusal(approved, code)
            raise WalletFlowRefused(code) from None
        self.kill_switch.check()  # raises the typed refusal when armed or unreadable
        return WalletPrepared(
            raw=raw,
            payload_digest=prepared.payload_digest,
            approval_digest=approved.digest,
            chain=chain,
            approved=approved,
            wallet_transaction=wallet_transaction,
        )

    def _record_refusal(self, approved: ApprovedIntent, reason: str) -> None:
        """Persist why an order stopped before the wallet. The refusal is the result.

        A record that cannot be written is missing evidence, not a reason to continue,
        so the log's own failure never replaces the typed refusal.
        """
        if self.refusals is None:
            return
        try:
            self.refusals.refuse(
                RefusedOrder(
                    order_id=f"order:{approved.idempotency_key}",
                    payload_fingerprint=approved.digest,
                    reason=reason,
                    refused_at=utcnow(),
                )
            )
        except Exception:  # noqa: BLE001 - the refusal stands without its record
            logger.warning(
                "could not record the refusal of %s", approved.idempotency_key, exc_info=True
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

        # Replay identity is the answer, not the order id: two different signatures over
        # the same order are two different transactions. A repeat of the same answer is
        # answered from the booking before broadcast, so it never reaches the venue again;
        # a different answer for an order already booked is a conflict, because appending
        # it would spend twice while the ledger books once.
        identity = _signed_identity(signed.signature, signed.payload_digest)
        booked = self._played(order, identity)
        if booked is not None:
            return booked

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
        self._book(journal)
        broadcast = WalletBroadcast(transaction_hash=tx_hash, signed=signed, journal=journal)
        self._remember(order, identity, broadcast)
        return broadcast

    async def complete_wallet_broadcast(
        self, prepared: WalletPrepared, transaction_hash: str, order: Order
    ) -> WalletBroadcast:
        """Verify what the wallet sent on-chain, then journal the venue receipt.

        For an EIP-1193 wallet there is no signature to check and no bytes to broadcast
        here: the wallet already sent the transaction. The chain is the authority, so the
        transaction is read back and ``from``/``to``/``value``/``data`` must match the
        object this process built from the approved bytes. Any difference, an unconfirmed
        transaction or an unreadable node is a typed refusal before the journal is touched.
        """
        target = prepared.wallet_transaction
        if target is None:
            raise WalletFlowRefused(
                TRANSACTION_SIGN_FAILED, "this chain expects a signature, not a broadcast hash"
            )
        if not transaction_hash:
            raise WalletFlowRefused("VENUE_ERROR", "the wallet returned no transaction hash")
        self._require_bound_order(prepared.approved, order)
        # Replay identity is the transaction hash, and it is checked before the chain is
        # read or the venue is reached: a repeat of the same confirmed hash is the same
        # on-chain swap and is answered from the booking, while a second, distinct hash is
        # a conflict — it must not be reported as a replay of the first, because the ledger
        # has already booked one fill for a different transaction.
        identity = _hash_identity(transaction_hash)
        booked = self._played(order, identity)
        if booked is not None:
            return booked
        reader = self.chain_transactions
        if reader is None:
            raise WalletFlowRefused("VENUE_ERROR", "this executor cannot read a chain receipt")
        try:
            on_chain = await reader.read(prepared.chain, transaction_hash)
        except Exception as exc:  # noqa: BLE001 - an unknown receipt is not a verified one
            raise WalletFlowRefused(getattr(exc, "code", "VENUE_ERROR")) from None
        if not on_chain.confirmed:
            raise WalletFlowRefused(
                TRANSACTION_WALLET_IN_FLIGHT, "the transaction is not confirmed"
            )
        if (
            on_chain.sender.lower() != prepared.approved.recipient.lower()
            or on_chain.to.lower() != target.to.lower()
            or on_chain.value != target.value
            or on_chain.data.lower() != target.data.lower()
        ):
            raise WalletFlowRefused(
                TRANSACTION_APPROVAL_MISMATCH,
                "the on-chain transaction does not match the approved order",
            )
        # The last kill-switch read sits immediately before the fill is booked, with no
        # await after it, so an arm cannot land between the check and the journal.
        self.kill_switch.check()
        proof = WalletBroadcastProof(
            transaction_hash=transaction_hash,
            payload_digest=prepared.payload_digest,
            approval_digest=prepared.approval_digest,
        )
        fill: Fill = await self.venue_submit(order, proof)
        if not fill.bookable or fill.transaction_digest != prepared.payload_digest:
            raise WalletFlowRefused(TRANSACTION_DIGEST_MISMATCH)
        journal = journal_from_fill(fill, chain=order.chain, token_address=order.token_address)
        self._book(journal)
        broadcast = WalletBroadcast(
            transaction_hash=transaction_hash, signed=proof, journal=journal
        )
        self._remember(order, identity, broadcast)
        return broadcast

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

    def _book(self, journal: Journal) -> None:
        """Append the journal once per group: the sink's own record outlives this process.

        The in-process booking is lost on a restart, so the durable group check is the
        backstop that stops two processes, or one process and its retry after a crash,
        from appending ``fill:{order_id}`` twice. A sink that cannot answer is treated as
        "not booked", which is the only safe reading of an absent capability.
        """
        if isinstance(self.sink, GroupAwareJournal) and self.sink.has_group(journal.group_id):
            return
        self.sink.append(journal)

    def _remember(self, order: Order, identity: str, broadcast: WalletBroadcast) -> None:
        """Record the one booking this order is now bound to, under its answer."""
        self._booked[order.id] = (identity, broadcast)

    def _played(self, order: Order, identity: str) -> WalletBroadcast | None:
        """The booking already made for this order and answer, or a refusal.

        A booking this process remembers is answered as a replay, and a different answer
        for an order it has booked is a conflict. The sink's group check is the durable
        backstop: ``fill:{order_id}`` can have been booked by an earlier run or another
        worker whose identity this process no longer holds. That booking cannot be proven
        to be this transaction, so it is refused as a conflict rather than reported as a
        replay: the ledger has already booked this order once, and appending or spending
        again would book it twice. A sink that cannot answer is treated as "not booked".
        """
        prior = self._booked.get(order.id)
        if prior is not None and prior[0] != identity:
            raise WalletFlowRefused(
                "IDEMPOTENCY_CONFLICT", "this order is already booked under another answer"
            )
        if isinstance(self.sink, GroupAwareJournal) and self.sink.has_group(f"fill:{order.id}"):
            if prior is None:
                raise WalletFlowRefused(
                    "IDEMPOTENCY_CONFLICT",
                    "this order was already booked by another run; the ledger holds it once",
                )
            return replace(prior[1], replayed=True)
        if prior is None:
            return None
        return replace(prior[1], replayed=True)
