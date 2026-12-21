# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for Solana v0 messages with address lookup tables and structural binding (L1).

The fixtures are constructed from the published Solana wire format (the version prefix,
the message header, static keys, a blockhash and compiled instructions) with
obviously-invalid key bytes. No key, funded address or live transaction is involved; the
one real public fixture is added in its own test with its provenance.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from ezchain_adapters.chains.chainbind import (
    BINDING_MAGIC,
    ChainBindingDecodeError,
)
from ezchain_adapters.chains.solana import (
    LookupTable,
    SolanaStructuralRefusal,
    b58encode,
    build_solana_v0_message,
    decode_solana_transaction,
    decode_solana_v0,
)

WALLET = bytes((0x11,)) * 32
OTHER_SIGNER = bytes((0x55,)) * 32
JUPITER = bytes((0x22,)) * 32
SYSTEM = bytes((0x33,)) * 32
TOKEN = bytes((0x44,)) * 32
FOREIGN = bytes((0x99,)) * 32
BLOCKHASH = bytes((0x77,)) * 32
TABLE = bytes((0x66,)) * 32
LOOKED_UP = bytes((0x88,)) * 32

ALLOWED = (b58encode(JUPITER), b58encode(SYSTEM), b58encode(TOKEN))


def binding_data(wallet: bytes = WALLET) -> bytes:
    """The binding payload's prefix; its body is not read by a structural decode."""
    return BINDING_MAGIC + b"\x00" * 8


def v0_message(
    *,
    signers: int = 1,
    static_keys: tuple[bytes, ...] = (WALLET, JUPITER),
    instructions: tuple[tuple[int, tuple[int, ...], bytes], ...] = ((1, (), binding_data()),),
    lookups: tuple[tuple[bytes, tuple[int, ...], tuple[int, ...]], ...] = (),
    blockhash: bytes = BLOCKHASH,
) -> bytes:
    return build_solana_v0_message(
        header=(signers, 0, 1),
        static_keys=static_keys,
        blockhash=blockhash,
        instructions=instructions,
        lookups=lookups,
    )


def tables(**resolved: tuple[bytes, ...]) -> dict[str, LookupTable]:
    return {
        address: LookupTable(address=address, addresses=keys) for address, keys in resolved.items()
    }


def test_a_lookup_table_is_one_ordered_address_list() -> None:
    # An on-chain address lookup table is one ordered list. The message's writable and
    # readonly index lists both address it: index 3 writable and index 1 readonly are
    # two positions in the same list, not positions in two separate lists.
    one, two, three, four = (bytes((value,)) * 32 for value in (0x81, 0x82, 0x83, 0x84))
    raw = v0_message(lookups=((TABLE, (3,), (1,)),))
    resolved = {
        b58encode(TABLE): LookupTable(address=b58encode(TABLE), addresses=(one, two, three, four))
    }

    decoded = decode_solana_v0(raw, lookup_tables=resolved, wallet=b58encode(WALLET))

    assert decoded.resolved_keys == (
        b58encode(WALLET),
        b58encode(JUPITER),
        b58encode(four),
        b58encode(two),
    )


def test_a_v0_message_with_one_lookup_table_is_decoded() -> None:
    raw = v0_message(lookups=((TABLE, (0,), ()),))
    resolved = tables(**{b58encode(TABLE): (LOOKED_UP,)})

    decoded = decode_solana_v0(raw, lookup_tables=resolved)

    assert decoded.version == "v0"
    assert decoded.fee_payer == b58encode(WALLET)
    assert decoded.blockhash == b58encode(BLOCKHASH)
    assert decoded.account_count == 3
    assert decoded.static_keys == (b58encode(WALLET), b58encode(JUPITER))
    assert decoded.resolved_keys == (b58encode(WALLET), b58encode(JUPITER), b58encode(LOOKED_UP))


def test_the_legacy_decoder_still_reads_the_binding_message() -> None:
    from ezchain_adapters.chains.solana import build_solana_transaction
    from ezchain_core.trust import DecodedFields

    fields = DecodedFields.from_mapping(
        {
            "chain": "solana",
            "cluster": "devnet",
            "mint": "Mint1111111111111111111111111111111111111111",
            "side": "buy",
            "amount": Decimal("1"),
            "minimum_output": Decimal("0"),
            "recipient": "Recipient1111111111111111111111111111111111",
            "program_id": "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
            "idempotency_key": "k-1",
        }
    )
    decoded = decode_solana_transaction(build_solana_transaction(fields))

    assert decoded.version == "legacy"


def test_a_second_required_signer_is_refused() -> None:
    raw = v0_message(signers=2, static_keys=(WALLET, OTHER_SIGNER, JUPITER))

    with pytest.raises(SolanaStructuralRefusal) as caught:
        decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET), allowed_programs=ALLOWED)

    assert caught.value.code == "TRANSACTION_UNSIGNED"


def test_a_fee_payer_that_is_not_the_wallet_is_refused() -> None:
    raw = v0_message(static_keys=(OTHER_SIGNER, JUPITER))

    with pytest.raises(SolanaStructuralRefusal) as caught:
        decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET), allowed_programs=ALLOWED)

    assert caught.value.code == "TRANSACTION_APPROVAL_MISMATCH"


def test_a_foreign_program_is_refused() -> None:
    raw = v0_message(static_keys=(WALLET, FOREIGN), instructions=((1, (), binding_data()),))

    with pytest.raises(SolanaStructuralRefusal) as caught:
        decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET), allowed_programs=ALLOWED)

    assert caught.value.code == "TRANSACTION_PROGRAM_MISMATCH"
    assert b58encode(FOREIGN) in str(caught.value)


def test_a_missing_lookup_table_is_refused() -> None:
    raw = v0_message(lookups=((TABLE, (0,), ()),))

    with pytest.raises(ChainBindingDecodeError) as caught:
        decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET), allowed_programs=ALLOWED)

    assert caught.value.code == "TRANSACTION_UNDECODABLE"


def test_a_short_lookup_table_is_refused() -> None:
    raw = v0_message(lookups=((TABLE, (0, 1), ()),))
    resolved = tables(**{b58encode(TABLE): (LOOKED_UP,)})

    with pytest.raises(ChainBindingDecodeError):
        decode_solana_v0(
            raw, lookup_tables=resolved, wallet=b58encode(WALLET), allowed_programs=ALLOWED
        )


def test_a_lookup_index_out_of_range_is_refused() -> None:
    raw = v0_message(lookups=((TABLE, (3,), ()),))
    resolved = tables(**{b58encode(TABLE): (LOOKED_UP,)})

    with pytest.raises(ChainBindingDecodeError):
        decode_solana_v0(
            raw, lookup_tables=resolved, wallet=b58encode(WALLET), allowed_programs=ALLOWED
        )


def test_a_truncated_v0_message_is_refused() -> None:
    raw = v0_message()[:-3]

    with pytest.raises(ChainBindingDecodeError):
        decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET), allowed_programs=ALLOWED)


def test_an_unknown_message_version_is_refused() -> None:
    raw = bytes((0x80, 0x80)) + v0_message()[2:]

    with pytest.raises(ChainBindingDecodeError):
        decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET), allowed_programs=ALLOWED)


def test_a_program_reached_through_a_lookup_table_is_still_checked() -> None:
    # The program id is the looked-up key, not a static one: the allow-list applies to
    # the resolved list, never only to the static keys.
    raw = v0_message(
        static_keys=(WALLET,),
        lookups=((TABLE, (0,), ()),),
        instructions=((1, (), binding_data()),),
    )
    resolved = tables(**{b58encode(TABLE): (FOREIGN,)})

    with pytest.raises(SolanaStructuralRefusal) as caught:
        decode_solana_v0(
            raw, lookup_tables=resolved, wallet=b58encode(WALLET), allowed_programs=ALLOWED
        )

    assert caught.value.code == "TRANSACTION_PROGRAM_MISMATCH"


def test_lookup_keys_resolve_in_solana_global_order() -> None:
    # Two tables: the first contributes a readonly key, the second a writable one.
    # Solana appends every table's writable keys first, then every table's readonly
    # keys, so index 2 is the second table's writable key, never the first's readonly.
    first, second = bytes((0x66,)) * 32, bytes((0x77,)) * 32
    readonly_key, writable_key = bytes((0x88,)) * 32, bytes((0x99,)) * 32
    raw = v0_message(
        lookups=((first, (), (0,)), (second, (0,), ())),
        instructions=((2, (), binding_data()),),
    )
    resolved = {
        b58encode(first): LookupTable(address=b58encode(first), addresses=(readonly_key,)),
        b58encode(second): LookupTable(address=b58encode(second), addresses=(writable_key,)),
    }

    decoded = decode_solana_v0(raw, lookup_tables=resolved, wallet=b58encode(WALLET))

    assert decoded.resolved_keys == (
        b58encode(WALLET),
        b58encode(JUPITER),
        b58encode(writable_key),
        b58encode(readonly_key),
    )
    assert decoded.instructions[0][0] == b58encode(writable_key)


def test_an_instruction_targeting_an_unknown_program_index_is_refused() -> None:
    raw = v0_message(instructions=((9, (), binding_data()),))

    with pytest.raises(ChainBindingDecodeError):
        decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET), allowed_programs=ALLOWED)


def test_to_fields_returns_a_valid_field_map() -> None:
    from ezchain_core.trust import DecodedFields

    raw = v0_message(instructions=((1, (), binding_data()),))
    order = DecodedFields.from_mapping(
        {
            "chain": "solana",
            "cluster": "mainnet",
            "mint": "Mint1111111111111111111111111111111111111111",
            "side": "buy",
            "amount": Decimal("1"),
            "minimum_output": Decimal("0"),
            "recipient": "Recipient1111111111111111111111111111111111",
            "program_id": "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
            "idempotency_key": "k-1",
        }
    )

    fields = decode_solana_v0(raw, lookup_tables={}, wallet=b58encode(WALLET)).to_fields(order)

    assert fields.chain == "solana"
    assert fields.amount == Decimal("1")
    assert fields.recipient == order.recipient
    assert fields.fee_payer == b58encode(WALLET)
    assert fields.version == "v0"
    assert fields.account_count == 2


def test_random_mutations_never_decode_into_an_accepted_binding() -> None:
    """A property test: flipping any byte either refuses or keeps the same program set."""
    raw = v0_message(lookups=((TABLE, (0,), ()),))
    resolved = tables(**{b58encode(TABLE): (LOOKED_UP,)})
    accepted = 0
    for index in range(len(raw)):
        for delta in (1, 0x80):
            mutated = bytearray(raw)
            mutated[index] = (mutated[index] + delta) % 256
            try:
                decoded = decode_solana_v0(
                    bytes(mutated),
                    lookup_tables=resolved,
                    wallet=b58encode(WALLET),
                    allowed_programs=ALLOWED,
                )
            except (ChainBindingDecodeError, SolanaStructuralRefusal, ValueError):
                continue
            accepted += 1
            # Anything that still decodes must still satisfy the structural rules.
            assert decoded.fee_payer == b58encode(WALLET)
            assert set(decoded.program_ids) <= set(ALLOWED)
    assert accepted < len(raw) * 2, "a mutation test that accepts everything proves nothing"


def test_a_real_public_v0_swap_fixture_decodes(tmp_path) -> None:
    """A recorded public Jupiter v0 swap: its bytes, provenance and hash are checked.

    Recorded per docs/CHAINS.md §2.2: source URL, retrieval date, sha256, and a no-secret
    note. The fixture is skipped with a reason when the recorded file is not present, so
    a fresh clone never pretends to have checked it.
    """
    import json
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures" / "chains" / "solana_v0_swap.json"
    if not fixture.exists():
        pytest.skip("no recorded Solana v0 swap fixture yet")
    record = json.loads(fixture.read_text(encoding="utf-8"))
    import base64
    import hashlib

    raw = base64.b64decode(record["message_base64"])
    assert hashlib.sha256(raw).hexdigest() == record["sha256"]
    tables_record = {
        address: LookupTable(address=address, addresses=tuple(keys))
        for address, keys in record["lookup_tables"].items()
    }
    decoded = decode_solana_v0(
        raw,
        lookup_tables=tables_record,
        wallet=record["wallet"],
        allowed_programs=tuple(record["allowed_programs"]),
    )
    assert decoded.version == "v0"
    assert decoded.fee_payer == record["wallet"]
