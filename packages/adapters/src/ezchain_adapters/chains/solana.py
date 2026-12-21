# SPDX-License-Identifier: AGPL-3.0-or-later
"""Solana unsigned-message decoder and builder.

The wire form is the published Solana message: a compact-u16 signature count of zero
(unsigned), then either the legacy message (a three-byte header, compact-u16 account keys,
a 32-byte recent blockhash and compact-u16 instructions) or the versioned form (a ``0x80``
prefix with the version byte, then the same layout with the address-lookup-table section
appended). The binding payload is carried as the data of the single memo instruction.
This module parses those bytes; it never signs and never holds a key. All key bytes are
documented non-secret test vectors.

A v0 message cannot be read without its lookup tables: the account indexes name entries
in tables the message only points at. :func:`decode_solana_v0` takes the tables the caller
already fetched (this module does no network I/O) and applies the structural rules from
ADR-0060 §2: the fee payer is the approved wallet and the only required signer, and every
invoked program is on the configured allow-list.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ezchain_core import ApprovedIntent
from ezchain_core.trust import DecodedFields

from .chainbind import (
    BINDING_MAGIC,
    ChainBindingDecodeError,
    decode_binding_payload,
    encode_binding_payload,
    fields_from_approval,
)

_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_FEE_PAYER_KEY = bytes((0x11,)) * 32
_PROGRAM_KEY = bytes((0x22,)) * 32
_TOKEN_PROGRAM_KEY = bytes((0x33,)) * 32
_BLOCKHASH = bytes((0x44,)) * 32
_MAX_KEYS = 64
# The versioned-message prefix: the top bit of the first byte after the signature count.
_VERSION_PREFIX = 0x80
_V0 = 0


def b58encode(raw: bytes) -> str:
    """Base58-encode bytes (the Solana address spelling), without external libraries."""
    if not raw:
        return ""
    number = int.from_bytes(raw, "big")
    out = ""
    while number:
        number, remainder = divmod(number, 58)
        out = _ALPHABET[remainder] + out
    leading = len(raw) - len(raw.lstrip(b"\x00"))
    return "1" * leading + out


def b58decode(text: str) -> bytes:
    """Decode a base58 string; a non-alphabet character is a decode failure."""
    number = 0
    for char in text:
        if char not in _ALPHABET:
            raise ChainBindingDecodeError("an account key is not base58")
        number = number * 58 + _ALPHABET.index(char)
    leading = len(text) - len(text.lstrip("1"))
    body = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    return b"\x00" * leading + body


def compact_u16(value: int) -> bytes:
    """Solana's short-vector length prefix: one to three little-endian 7-bit groups."""
    if not 0 <= value <= 0xFFFF:
        raise ChainBindingDecodeError("a compact length is out of range")
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _read_compact_u16(raw: bytes, offset: int) -> tuple[int, int]:
    value = 0
    for shift in (0, 7, 14):
        if offset >= len(raw):
            raise ChainBindingDecodeError("a compact length is truncated")
        byte = raw[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            if shift and value < (1 << shift):
                raise ChainBindingDecodeError("a compact length is non-canonical")
            return value, offset
    raise ChainBindingDecodeError("a compact length is malformed")


def build_solana_transaction(fields: DecodedFields) -> bytes:
    """Build the unsigned legacy message carrying ``fields`` in its memo instruction."""
    payload = encode_binding_payload(fields)
    out = bytearray(compact_u16(0))  # no signatures: this is an unsigned message
    out += bytes((1, 0, 1))  # one required signer, no readonly signed, one readonly unsigned
    out += compact_u16(3)
    out += _FEE_PAYER_KEY + _PROGRAM_KEY + _TOKEN_PROGRAM_KEY
    out += _BLOCKHASH
    out += compact_u16(1)  # one memo instruction
    out += bytes((1,))  # program id index: the program key
    out += compact_u16(0)  # no accounts in the memo
    out += compact_u16(len(payload))
    out += payload
    return bytes(out)


def decode_solana_transaction(raw: bytes) -> DecodedFields:
    """Decode an unsigned Solana message into the trust boundary's field map.

    Both forms are read: the legacy message as before, and a v0 message whose lookup
    tables are empty (a v0 message that needs a table is refused here, because this
    entry point has no way to fetch one; use :func:`decode_solana_v0`).
    """
    if not isinstance(raw, bytes) or not raw:
        raise ChainBindingDecodeError("the transaction is empty")
    signatures, offset = _read_compact_u16(raw, 0)
    if signatures != 0:
        raise ChainBindingDecodeError("a signed transaction is not an unsigned approval")
    version = "legacy"
    if offset < len(raw) and raw[offset] & _VERSION_PREFIX:
        if raw[offset] != _VERSION_PREFIX:
            raise ChainBindingDecodeError("the message version is unsupported")
        version = "v0"
        offset += 1
    if offset + 3 > len(raw):
        raise ChainBindingDecodeError("the message header is truncated")
    header = raw[offset : offset + 3]
    offset += 3
    if header[0] != 1:
        raise ChainBindingDecodeError("the signer set is not the approved wallet")
    count, offset = _read_compact_u16(raw, offset)
    if not 2 <= count <= _MAX_KEYS:
        raise ChainBindingDecodeError("the account list is outside policy")
    keys = []
    for _ in range(count):
        if offset + 32 > len(raw):
            raise ChainBindingDecodeError("an account key is truncated")
        keys.append(raw[offset : offset + 32])
        offset += 32
    if offset + 32 > len(raw):
        raise ChainBindingDecodeError("the blockhash is truncated")
    blockhash = raw[offset : offset + 32]
    offset += 32
    instructions, offset = _read_compact_u16(raw, offset)
    if instructions != 1:
        raise ChainBindingDecodeError("the instruction layout is unsupported")
    program_index = raw[offset] if offset < len(raw) else -1
    offset += 1
    if not 0 <= program_index < count:
        raise ChainBindingDecodeError("the instruction targets an unknown program")
    accounts, offset = _read_compact_u16(raw, offset)
    if accounts != 0:
        raise ChainBindingDecodeError("the binding instruction has unexpected accounts")
    size, offset = _read_compact_u16(raw, offset)
    if offset + size > len(raw):
        raise ChainBindingDecodeError("the binding instruction data is truncated")
    data = raw[offset : offset + size]
    offset += size
    if version == "v0":
        lookups, offset = _read_compact_u16(raw, offset)
        if lookups:
            raise ChainBindingDecodeError(
                "this v0 message needs address lookup tables; decode it with decode_solana_v0"
            )
    if offset != len(raw) or not data.startswith(BINDING_MAGIC):
        raise ChainBindingDecodeError("the transaction has no single binding instruction")
    return replace(
        decode_binding_payload(data),
        fee_payer=b58encode(keys[0]),
        blockhash=b58encode(blockhash),
        version=version,
        size_bytes=len(raw),
        account_count=count,
        instruction_count=instructions,
        token_program_id=b58encode(keys[2]) if count > 2 else None,
    )


@dataclass(frozen=True)
class LookupTable:
    """One address lookup table's contents, already fetched by the caller.

    On chain a table is one ordered address list. The message's writable and readonly
    index lists both address it: each index is a position in this one list, and the
    writable or readonly list only decides where the resolved key is placed.
    """

    address: str
    addresses: tuple[bytes, ...] = ()

    def key(self, index: int) -> bytes:
        if not 0 <= index < len(self.addresses):
            raise ChainBindingDecodeError(f"the lookup table {self.address} has no index {index}")
        return self.addresses[index]


class SolanaStructuralRefusal(ValueError):
    """A transaction that is decodable but not the approved order's shape (ADR-0060 §2)."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class SolanaV0Message:
    """A decoded v0 message: the header, every resolved key, and the instructions."""

    fee_payer: str
    blockhash: str
    header: tuple[int, int, int]
    static_keys: tuple[str, ...]
    resolved_keys: tuple[str, ...]
    instructions: tuple[tuple[str, tuple[int, ...], bytes], ...]
    version: str = "v0"
    size_bytes: int = 0
    account_count: int = 0
    instruction_count: int = 0
    token_program_id: str | None = None

    @property
    def program_ids(self) -> tuple[str, ...]:
        return tuple(program for program, _, _ in self.instructions)

    def to_fields(self, order: DecodedFields) -> DecodedFields:
        """The approved order fields with this message's native observations attached.

        The message carries no order fields of its own, so the caller passes the
        decoded order and every structural observation here is added to it.
        """
        return replace(
            order,
            fee_payer=self.fee_payer,
            blockhash=self.blockhash,
            version=self.version,
            size_bytes=self.size_bytes,
            account_count=self.account_count,
            instruction_count=self.instruction_count,
            token_program_id=self.token_program_id,
        )


def build_solana_v0_message(
    *,
    header: tuple[int, int, int],
    static_keys: tuple[bytes, ...],
    blockhash: bytes,
    instructions: tuple[tuple[int, tuple[int, ...], bytes], ...],
    lookups: tuple[tuple[bytes, tuple[int, ...], tuple[int, ...]], ...] = (),
) -> bytes:
    """Build an unsigned v0 message (no signatures) from its parts.

    ``lookups`` is one ``(table address, writable indexes, readonly indexes)`` per table.
    """
    out = bytearray(compact_u16(0))
    out += bytes((_VERSION_PREFIX | _V0,))
    out += bytes(header)
    out += compact_u16(len(static_keys))
    for key in static_keys:
        out += key
    out += blockhash
    out += compact_u16(len(instructions))
    for program_index, accounts, data in instructions:
        out += bytes((program_index,))
        out += compact_u16(len(accounts))
        for account in accounts:
            out += bytes((account,))
        out += compact_u16(len(data))
        out += data
    out += compact_u16(len(lookups))
    for address, writable, readonly in lookups:
        out += address
        out += compact_u16(len(writable))
        out += bytes(writable)
        out += compact_u16(len(readonly))
        out += bytes(readonly)
    return bytes(out)


def decode_solana_v0(
    raw: bytes,
    *,
    lookup_tables: dict[str, LookupTable],
    wallet: str | None = None,
    allowed_programs: tuple[str, ...] = (),
) -> SolanaV0Message:
    """Decode an unsigned v0 message, resolving its lookup tables.

    The lookup tables are supplied by the caller (this function does no I/O). A table
    that is unreadable, short, or missing an index refuses ``TRANSACTION_UNDECODABLE``.
    With ``wallet`` given, the fee payer must be it and be the only required signer.
    Every invoked program must be in ``allowed_programs`` when that is not empty.
    """
    if not isinstance(raw, bytes) or not raw:
        raise ChainBindingDecodeError("the transaction is empty")
    signatures, offset = _read_compact_u16(raw, 0)
    if signatures != 0:
        raise ChainBindingDecodeError("a signed transaction is not an unsigned approval")
    if offset >= len(raw) or raw[offset] != _VERSION_PREFIX | _V0:
        raise ChainBindingDecodeError("the message is not a v0 message")
    offset += 1
    if offset + 3 > len(raw):
        raise ChainBindingDecodeError("the message header is truncated")
    header = tuple(raw[offset : offset + 3])
    offset += 3
    count, offset = _read_compact_u16(raw, offset)
    if not 1 <= count <= _MAX_KEYS:
        raise ChainBindingDecodeError("the account list is outside policy")
    static_keys: list[bytes] = []
    for _ in range(count):
        if offset + 32 > len(raw):
            raise ChainBindingDecodeError("an account key is truncated")
        static_keys.append(raw[offset : offset + 32])
        offset += 32
    if offset + 32 > len(raw):
        raise ChainBindingDecodeError("the blockhash is truncated")
    blockhash = raw[offset : offset + 32]
    offset += 32
    instruction_count, offset = _read_compact_u16(raw, offset)
    compiled: list[tuple[int, tuple[int, ...], bytes]] = []
    for _ in range(instruction_count):
        if offset >= len(raw):
            raise ChainBindingDecodeError("an instruction is truncated")
        program_index = raw[offset]
        offset += 1
        accounts_count, offset = _read_compact_u16(raw, offset)
        if offset + accounts_count > len(raw):
            raise ChainBindingDecodeError("an instruction account list is truncated")
        accounts = tuple(raw[offset : offset + accounts_count])
        offset += accounts_count
        size, offset = _read_compact_u16(raw, offset)
        if offset + size > len(raw):
            raise ChainBindingDecodeError("an instruction data is truncated")
        data = raw[offset : offset + size]
        offset += size
        compiled.append((program_index, accounts, data))
    lookup_count, offset = _read_compact_u16(raw, offset)
    resolved: list[bytes] = list(static_keys)
    lookups: list[tuple[LookupTable, tuple[int, ...], tuple[int, ...]]] = []
    for _ in range(lookup_count):
        if offset + 32 > len(raw):
            raise ChainBindingDecodeError("a lookup table address is truncated")
        address = b58encode(raw[offset : offset + 32])
        offset += 32
        writable_count, offset = _read_compact_u16(raw, offset)
        if offset + writable_count > len(raw):
            raise ChainBindingDecodeError("a lookup writable index list is truncated")
        writable = tuple(raw[offset : offset + writable_count])
        offset += writable_count
        readonly_count, offset = _read_compact_u16(raw, offset)
        if offset + readonly_count > len(raw):
            raise ChainBindingDecodeError("a lookup readonly index list is truncated")
        readonly = tuple(raw[offset : offset + readonly_count])
        offset += readonly_count
        table = lookup_tables.get(address)
        if table is None:
            raise ChainBindingDecodeError(f"the lookup table {address} is not available")
        lookups.append((table, writable, readonly))
    # Solana appends every table's writable keys before any table's readonly keys, and
    # each index addresses its own table's one ordered address list.
    for table, writable, _ in lookups:
        for index in writable:
            resolved.append(table.key(index))
    for table, _, readonly in lookups:
        for index in readonly:
            resolved.append(table.key(index))
    if offset != len(raw):
        raise ChainBindingDecodeError("the v0 message has trailing bytes")

    for program_index, _, _ in compiled:
        if not 0 <= program_index < len(resolved):
            raise ChainBindingDecodeError("an instruction targets an unknown program")
    fee_payer = b58encode(static_keys[0])
    if wallet is not None:
        if header[0] != 1:
            raise SolanaStructuralRefusal(
                "TRANSACTION_UNSIGNED", f"{header[0]} required signers; the approval has one"
            )
        if fee_payer != wallet:
            raise SolanaStructuralRefusal(
                "TRANSACTION_APPROVAL_MISMATCH", "the fee payer is not the approved wallet"
            )
    allowed = set(allowed_programs)
    if allowed:
        for program_index, _, _ in compiled:
            program = b58encode(resolved[program_index])
            if program not in allowed:
                raise SolanaStructuralRefusal(
                    "TRANSACTION_PROGRAM_MISMATCH", f"program {program} is not on the allow-list"
                )
    return SolanaV0Message(
        fee_payer=fee_payer,
        blockhash=b58encode(blockhash),
        header=(header[0], header[1], header[2]),
        static_keys=tuple(b58encode(key) for key in static_keys),
        resolved_keys=tuple(b58encode(key) for key in resolved),
        instructions=tuple(
            (b58encode(resolved[program]), accounts, data) for program, accounts, data in compiled
        ),
        size_bytes=len(raw),
        account_count=len(resolved),
        instruction_count=instruction_count,
        token_program_id=None,
    )


class SolanaBuilder:
    """Builds unsigned Solana messages from an immutable approval only."""

    async def prepare(self, approved: ApprovedIntent) -> bytes:
        fields = fields_from_approval(
            approved,
            fee_payer=b58encode(_FEE_PAYER_KEY),
            blockhash=b58encode(_BLOCKHASH),
            version="legacy",
            token_program_id=b58encode(_TOKEN_PROGRAM_KEY),
        )
        return build_solana_transaction(fields)


__all__ = [
    "LookupTable",
    "SolanaBuilder",
    "SolanaStructuralRefusal",
    "SolanaV0Message",
    "b58decode",
    "b58encode",
    "build_solana_transaction",
    "build_solana_v0_message",
    "compact_u16",
    "decode_solana_transaction",
    "decode_solana_v0",
]
