# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bind a real Jupiter swap message to the approval before anything signs it (ADR-0060 §2).

This is the structure half of the binding, read from the bytes that will be signed: who
pays, who signs, which programs run, which token accounts the swap reads and pays into,
and the amount and floor in Jupiter's own instruction. The effect half, what a simulation
says the bytes do to the wallet, is :mod:`ezchain_adapters.chains.solana_live`.

The prepared bytes are the *message*, because that is what an ed25519 signature covers.
The signature-count prefix belongs to the wire transaction and is added when it is sent.

Everything here is pure and offline, so the signer process can repeat it without an RPC
endpoint. It needs no lookup tables: the runtime only runs a program named in the
message's own key list, and the wallet's accounts are matched by derivation. An account
that sits in a table is treated as unresolved, never as a match.

The message has no field for the cluster or the idempotency key. Those two are carried
over from the approval and are not evidence about the bytes. The amount and the floor are
read from the end of the instruction, after a route plan this module does not parse, so
the simulated effect stays the authority on what moves.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from typing import Final

from ezchain_core import (
    TRANSACTION_APPROVAL_MISMATCH,
    TRANSACTION_MINT_MISMATCH,
    TRANSACTION_NOT_APPROVABLE,
    TRANSACTION_PROGRAM_MISMATCH,
    TRANSACTION_RECIPIENT_MISMATCH,
    TRANSACTION_UNDECODABLE,
    ApprovedIntent,
    PreparedTransaction,
    TransactionDecodeError,
    TransactionPayload,
)

from .chainbind import ChainBindingDecodeError
from .solana import (
    LookupTable,
    SolanaStructuralRefusal,
    SolanaV0Message,
    b58decode,
    b58encode,
    decode_solana_v0,
)

JUPITER_PROGRAM: Final = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
COMPUTE_BUDGET_PROGRAM: Final = "ComputeBudget111111111111111111111111111111"
ATA_PROGRAM: Final = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
SYSTEM_PROGRAM: Final = "11111111111111111111111111111111"
TOKEN_PROGRAM: Final = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM: Final = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
TOKEN_PROGRAMS: Final = (TOKEN_PROGRAM, TOKEN_2022_PROGRAM)
USDC_MINT: Final = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDC_DECIMALS: Final = 6

SOLANA_CHAIN: Final = "solana"
SOLANA_CLUSTER: Final = "mainnet-beta"
SIGNATURE_BYTES: Final = 64
BASE_FEE_LAMPORTS: Final = 5_000

# A swap calls three programs and no others. The accepted list in ADR-0060 §2 is wider; this
# is the subset a swap between two token accounts needs. Native SOL is never wrapped or
# unwrapped here, so no top-level System or Token instruction is ever expected, and one
# that appears (a transfer, a delegate approval, a close) refuses.
SWAP_PROGRAMS: Final = (COMPUTE_BUDGET_PROGRAM, ATA_PROGRAM, JUPITER_PROGRAM)

# Jupiter v6 exact-in instructions, by Anchor discriminator. Anything else refuses.
_ROUTE: Final = bytes.fromhex("e517cb977ae3ad2a")
_SHARED_ROUTE: Final = bytes.fromhex("c1209b3341d69c81")
# in_amount u64, quoted_out_amount u64, slippage_bps u16, platform_fee_bps u8.
_ROUTE_TAIL: Final = 19
_BPS: Final = 10_000
_MAX_COMPUTE_UNITS: Final = 1_400_000

_P: Final = 2**255 - 19
_D: Final = (-121665 * pow(121666, _P - 2, _P)) % _P


class SolanaSwapRefused(TransactionDecodeError):
    """The message is not the approved swap. ``code`` is the reason the pipeline records."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class SwapBinding:
    """What the message itself says it will do."""

    message: SolanaV0Message
    in_raw: int
    quoted_out_raw: int
    slippage_bps: int
    source_account: str
    destination_account: str
    priority_fee_lamports: int
    creates: tuple[str, ...]

    @property
    def min_out_raw(self) -> tuple[int, int]:
        """The on-chain floor, rounded down and up: the venue publishes the rounded-up one."""
        scaled = self.quoted_out_raw * (_BPS - self.slippage_bps)
        return scaled // _BPS, -(-scaled // _BPS)


def _on_curve(key: bytes) -> bool:
    """True when ``key`` decompresses to an ed25519 point, so it could have a private key."""
    y = int.from_bytes(key, "little") & ((1 << 255) - 1)
    if y >= _P:
        return False
    numerator = (y * y - 1) % _P
    denominator = (_D * y * y + 1) % _P
    x_squared = numerator * pow(denominator, _P - 2, _P) % _P
    return x_squared == 0 or pow(x_squared, (_P - 1) // 2, _P) == 1


@lru_cache(maxsize=1024)
def associated_token_account(wallet: str, mint: str, token_program: str = TOKEN_PROGRAM) -> str:
    """The wallet's one canonical account for ``mint``, derived and never looked up."""
    seeds = b58decode(wallet) + b58decode(token_program) + b58decode(mint)
    program = b58decode(ATA_PROGRAM)
    for bump in range(255, -1, -1):
        candidate = hashlib.sha256(
            seeds + bytes((bump,)) + program + b"ProgramDerivedAddress"
        ).digest()
        if not _on_curve(candidate):
            return b58encode(candidate)
    raise ValueError("no program address exists for these seeds")


def associated_token_accounts(wallet: str, mint: str) -> tuple[str, ...]:
    """The canonical account under each token program: only one of them exists on chain."""
    return tuple(associated_token_account(wallet, mint, program) for program in TOKEN_PROGRAMS)


def message_from_transaction(transaction: bytes) -> bytes:
    """The message inside an unsigned wire transaction with one empty signature slot."""
    if len(transaction) <= 1 + SIGNATURE_BYTES or transaction[0] != 1:
        raise SolanaSwapRefused(
            TRANSACTION_UNDECODABLE, "the build is not a transaction with one signature"
        )
    if any(transaction[1 : 1 + SIGNATURE_BYTES]):
        raise SolanaSwapRefused(TRANSACTION_UNDECODABLE, "the build is already signed")
    return transaction[1 + SIGNATURE_BYTES :]


def wire_transaction(message: bytes, signature: bytes = bytes(SIGNATURE_BYTES)) -> bytes:
    """The bytes a node accepts: one signature, then the message it covers."""
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError("a Solana signature is 64 bytes")
    return b"\x01" + signature + message


def transaction_signature(signature: bytes) -> str:
    """The transaction's own identifier on chain, known before it is sent."""
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError("a Solana signature is 64 bytes")
    return b58encode(signature)


class _UnresolvedTables(dict[str, LookupTable]):
    """Stands in for every table: the caller never trusts a key past the static list."""

    def get(self, key: str, default: object = None) -> LookupTable:
        return LookupTable(key, tuple(bytes(32) for _ in range(256)))


def decode_message(
    message: bytes, *, wallet: str, lookup_tables: dict[str, LookupTable] | None = None
) -> SolanaV0Message:
    """Decode the message with the wallet as fee payer and only signer."""
    if not isinstance(message, bytes) or not message:
        raise SolanaSwapRefused(TRANSACTION_UNDECODABLE, "the prepared message is empty")
    tables = _UnresolvedTables() if lookup_tables is None else lookup_tables
    try:
        return decode_solana_v0(b"\x00" + message, lookup_tables=tables, wallet=wallet)
    except SolanaStructuralRefusal as exc:
        raise SolanaSwapRefused(exc.code, exc.detail) from None
    except ChainBindingDecodeError as exc:
        raise SolanaSwapRefused(TRANSACTION_UNDECODABLE, str(exc)) from None


def _priority_fee(instructions: list[bytes]) -> int:
    """The priority fee in lamports the compute-budget instructions commit to."""
    seen: dict[int, int] = {}
    widths = {1: 4, 2: 4, 3: 8, 4: 4}
    for data in instructions:
        tag = data[0] if data else -1
        if tag not in widths or len(data) != 1 + widths[tag] or tag in seen:
            raise SolanaSwapRefused(TRANSACTION_UNDECODABLE, "an unknown compute-budget request")
        seen[tag] = int.from_bytes(data[1:], "little")
    price = seen.get(3, 0)
    if price == 0:
        return 0
    limit = seen.get(2)
    if limit is None:
        raise SolanaSwapRefused(
            TRANSACTION_UNDECODABLE, "a priority price without a compute limit has no known cost"
        )
    return -(-min(limit, _MAX_COMPUTE_UNITS) * price // 1_000_000)


def read_swap(
    message: bytes,
    *,
    wallet: str,
    in_mint: str,
    out_mint: str,
    max_priority_fee_lamports: int | None = None,
) -> SwapBinding:
    """Read one exact-in Jupiter swap between the wallet's own two token accounts.

    Refuses anything else: another program, a second swap, a source or destination that is
    not the wallet's canonical account, a platform fee, or a priority fee over the cap.
    ``max_priority_fee_lamports`` is ``None`` only where no cap is known; it is not checked
    then, and the caller that knows the cap checks it.
    """
    decoded = decode_message(message, wallet=wallet)
    static = decoded.static_keys

    def account(accounts: tuple[int, ...], position: int) -> str | None:
        """The static key at ``position``; ``None`` when it is missing or in a table."""
        if position >= len(accounts) or accounts[position] >= len(static):
            return None
        return static[accounts[position]]

    static_programs = set(static)
    budget: list[bytes] = []
    creates: list[str] = []
    swaps: list[tuple[tuple[int, ...], bytes]] = []
    for program, accounts, data in decoded.instructions:
        if program not in SWAP_PROGRAMS or program not in static_programs:
            raise SolanaSwapRefused(
                TRANSACTION_PROGRAM_MISMATCH, f"program {program} is not part of a swap"
            )
        if program == COMPUTE_BUDGET_PROGRAM:
            budget.append(data)
        elif program == ATA_PROGRAM:
            created = account(accounts, 1)
            if data not in (b"", b"\x00", b"\x01") or created is None:
                raise SolanaSwapRefused(
                    TRANSACTION_UNDECODABLE, "an account instruction is not a plain creation"
                )
            if account(accounts, 0) != wallet or account(accounts, 2) != wallet:
                raise SolanaSwapRefused(
                    TRANSACTION_RECIPIENT_MISMATCH, "a created account is not the wallet's own"
                )
            creates.append(created)
        else:
            swaps.append((accounts, data))
    if len(swaps) != 1:
        raise SolanaSwapRefused(
            TRANSACTION_UNDECODABLE, f"{len(swaps)} swaps in a message approved for one"
        )

    accounts, data = swaps[0]
    kind = data[:8]
    if kind == _ROUTE:
        authority, source, destination, mint_at = 1, 2, 3, 5
        # The optional explicit destination: the program's own id means "not given".
        if account(accounts, 4) != JUPITER_PROGRAM:
            raise SolanaSwapRefused(
                TRANSACTION_RECIPIENT_MISMATCH, "the swap names another destination account"
            )
    elif kind == _SHARED_ROUTE:
        authority, source, destination, mint_at = 2, 3, 6, 8
    else:
        raise SolanaSwapRefused(TRANSACTION_UNDECODABLE, "an unknown Jupiter instruction")
    if len(data) < 8 + _ROUTE_TAIL:
        raise SolanaSwapRefused(TRANSACTION_UNDECODABLE, "the swap instruction is truncated")
    if account(accounts, authority) != wallet:
        raise SolanaSwapRefused(
            TRANSACTION_APPROVAL_MISMATCH, "the swap is not authorised by the wallet"
        )
    source_account = account(accounts, source)
    if source_account not in associated_token_accounts(wallet, in_mint):
        raise SolanaSwapRefused(
            TRANSACTION_MINT_MISMATCH, "the swap does not spend the approved token"
        )
    destination_account = account(accounts, destination)
    if destination_account not in associated_token_accounts(wallet, out_mint):
        raise SolanaSwapRefused(
            TRANSACTION_RECIPIENT_MISMATCH,
            "the swap does not pay the wallet's account for the approved token",
        )
    named_mint = account(accounts, mint_at)
    if named_mint is not None and named_mint != out_mint:
        raise SolanaSwapRefused(TRANSACTION_MINT_MISMATCH, "the swap names another output token")

    tail = data[-_ROUTE_TAIL:]
    in_raw = int.from_bytes(tail[0:8], "little")
    quoted_out_raw = int.from_bytes(tail[8:16], "little")
    slippage_bps = int.from_bytes(tail[16:18], "little")
    if in_raw <= 0 or quoted_out_raw <= 0 or slippage_bps > _BPS:
        raise SolanaSwapRefused(TRANSACTION_UNDECODABLE, "the swap amounts are not readable")
    if tail[18] != 0:
        raise SolanaSwapRefused(
            TRANSACTION_APPROVAL_MISMATCH, "the swap pays a platform fee nobody approved"
        )
    priority_fee = _priority_fee(budget)
    if max_priority_fee_lamports is not None and priority_fee > max_priority_fee_lamports:
        raise SolanaSwapRefused(
            TRANSACTION_APPROVAL_MISMATCH,
            f"priority fee {priority_fee} lamports is over the cap {max_priority_fee_lamports}",
        )
    return SwapBinding(
        message=decoded,
        in_raw=in_raw,
        quoted_out_raw=quoted_out_raw,
        slippage_bps=slippage_bps,
        source_account=source_account,
        destination_account=destination_account,
        priority_fee_lamports=priority_fee,
        creates=tuple(creates),
    )


def swap_mints(approved: ApprovedIntent) -> tuple[str, str]:
    """``(input, output)`` for an approval: a buy spends USDC, a sell receives it."""
    if approved.mint == USDC_MINT:
        raise SolanaSwapRefused(TRANSACTION_NOT_APPROVABLE, "USDC is the settlement asset")
    return (USDC_MINT, approved.mint) if approved.side == "buy" else (approved.mint, USDC_MINT)


def to_raw(amount: Decimal, decimals: int) -> int:
    """An approved amount in raw units; one finer than the token can hold refuses."""
    scaled = amount.scaleb(decimals)
    whole = int(scaled)
    if scaled != whole:
        raise SolanaSwapRefused(
            TRANSACTION_NOT_APPROVABLE, "the approved amount is finer than the token's units"
        )
    return whole


def bind_swap(
    message: bytes,
    approved: ApprovedIntent,
    *,
    token_decimals: int | None,
    max_priority_fee_lamports: int | None = None,
    last_valid_block_height: int | None = None,
) -> PreparedTransaction:
    """The prepared transaction for this message, its trade fields read from the bytes."""
    if approved.chain != SOLANA_CHAIN or approved.cluster != SOLANA_CLUSTER:
        raise SolanaSwapRefused(TRANSACTION_NOT_APPROVABLE, "the approval is for another chain")
    if (
        isinstance(token_decimals, bool)
        or not isinstance(token_decimals, int)
        or not 0 <= token_decimals <= 18
    ):
        raise SolanaSwapRefused(TRANSACTION_NOT_APPROVABLE, "the token's decimals are unknown")
    in_mint, out_mint = swap_mints(approved)
    swap = read_swap(
        message,
        wallet=approved.recipient,
        in_mint=in_mint,
        out_mint=out_mint,
        max_priority_fee_lamports=max_priority_fee_lamports,
    )
    buying = approved.side == "buy"
    in_decimals = USDC_DECIMALS if buying else token_decimals
    out_decimals = token_decimals if buying else USDC_DECIMALS
    down, up = swap.min_out_raw
    floor = up if to_raw(approved.min_out, out_decimals) == up else down
    return PreparedTransaction(
        raw=message,
        payload=TransactionPayload(
            cluster=approved.cluster,
            program_id=JUPITER_PROGRAM,
            mint=approved.mint,
            side=approved.side,
            amount=Decimal(swap.in_raw).scaleb(-in_decimals),
            min_out=Decimal(floor).scaleb(-out_decimals),
            recipient=swap.message.fee_payer,
            idempotency_key=approved.idempotency_key,
        ),
        token_decimals=token_decimals,
        last_valid_block_height=last_valid_block_height,
    )


@dataclass(frozen=True)
class SolanaSwapDecoder:
    """The offline decoder the signer process repeats before it touches a key."""

    max_priority_fee_lamports: int | None = None

    def decode(
        self, raw: bytes, approved: ApprovedIntent, *, token_decimals: int | None = None
    ) -> PreparedTransaction:
        return bind_swap(
            raw,
            approved,
            token_decimals=token_decimals,
            max_priority_fee_lamports=self.max_priority_fee_lamports,
        )

    def transaction_id(self, signature: bytes) -> str:
        return transaction_signature(signature)


__all__ = [
    "ATA_PROGRAM",
    "BASE_FEE_LAMPORTS",
    "COMPUTE_BUDGET_PROGRAM",
    "JUPITER_PROGRAM",
    "SIGNATURE_BYTES",
    "SOLANA_CHAIN",
    "SOLANA_CLUSTER",
    "SYSTEM_PROGRAM",
    "SWAP_PROGRAMS",
    "TOKEN_2022_PROGRAM",
    "TOKEN_PROGRAM",
    "TOKEN_PROGRAMS",
    "USDC_DECIMALS",
    "USDC_MINT",
    "SolanaSwapDecoder",
    "SolanaSwapRefused",
    "SwapBinding",
    "associated_token_account",
    "associated_token_accounts",
    "bind_swap",
    "decode_message",
    "message_from_transaction",
    "read_swap",
    "swap_mints",
    "to_raw",
    "transaction_signature",
    "wire_transaction",
]
