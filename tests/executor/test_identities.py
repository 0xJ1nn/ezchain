# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several signing identities per chain, each with its own policy.

All handles here are public metadata: a fingerprint is a SHA-256 of a test label and the
addresses are obvious placeholders. No test can spend anything, and the store is expected
to hold no key material at all.
"""

from __future__ import annotations

import hashlib
import json
import stat
from decimal import Decimal

import pytest

from ezchain_core import KeyHandle
from ezchain_executor import (
    IdentityError,
    IdentityPolicy,
    IdentityStore,
    IdentityStoreError,
    SigningIdentity,
)

OWNER = "user:alice"
OTHER = "user:bob"
SOLANA_TOKEN = "Mint1111111111111111111111111111111111111111"
OTHER_TOKEN = "Mint2222222222222222222222222222222222222222"


def fingerprint(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


def handle(
    *,
    handle_id: str = "h-hot-1",
    owner: str = OWNER,
    chain: str = "solana",
    address: str = "Wallet11111111111111111111111111111111111111",
    label: str = "hot-1",
) -> KeyHandle:
    return KeyHandle(
        handle_id=handle_id,
        owner=owner,
        custody="local_vault",
        chain=chain,
        address=address,
        fingerprint=fingerprint(label),
    )


def policy(
    *,
    label: str = "Main hot",
    chain: str = "solana",
    per_trade: str = "100",
    per_day: str = "500",
    tokens: tuple[str, ...] = (),
    enabled: bool = True,
) -> IdentityPolicy:
    return IdentityPolicy(
        label=label,
        chain=chain,
        max_per_trade_usd=Decimal(per_trade),
        max_per_day_usd=Decimal(per_day),
        token_allowlist=tokens,
        enabled=enabled,
    )


def test_a_policy_refuses_impossible_caps() -> None:
    with pytest.raises(IdentityError):
        policy(per_trade="0")
    with pytest.raises(IdentityError):
        policy(per_trade="600", per_day="500")
    with pytest.raises(IdentityError):
        policy(label="")
    with pytest.raises(IdentityError):
        policy(chain="")
    with pytest.raises(IdentityError):
        policy(tokens=("",))


def test_an_identity_and_its_policy_name_the_same_chain() -> None:
    with pytest.raises(IdentityError):
        SigningIdentity(handle=handle(chain="solana"), policy=policy(chain="evm"))


def test_a_wallet_holds_several_identities_on_one_chain(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    hot = store.register(handle(handle_id="h-hot-1", label="hot-1"), policy(label="Main hot"))
    cold = store.register(
        handle(
            handle_id="h-cold-1",
            address="Cold11111111111111111111111111111111111111",
            label="cold-1",
        ),
        policy(label="Cold key", per_trade="40", per_day="200"),
    )

    listed = store.identities(OWNER, chain="solana")
    assert {item.handle.handle_id for item in listed} == {"h-hot-1", "h-cold-1"}
    assert hot.policy.label == "Main hot"
    assert cold.policy.max_per_trade_usd == Decimal("40")
    assert store.identities(OTHER) == ()


def test_the_operator_view_lists_every_owner(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(handle_id="h-hot-1"), policy())
    store.register(handle(handle_id="h-bob-1", owner=OTHER), policy())
    assert {item.handle.owner for item in store.all()} == {OWNER, OTHER}


def test_the_store_file_is_private_and_holds_only_public_metadata(tmp_path) -> None:
    path = tmp_path / "identities.json"
    store = IdentityStore(path)
    store.register(handle(), policy())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    document = json.loads(path.read_text())
    assert set(document) == {"version", "identities"}
    record = document["identities"][0]
    assert set(record) == {"handle", "policy"}
    rendered = path.read_text().lower()
    for forbidden in ("private", "secret", "passphrase", "seed", "mnemonic"):
        assert forbidden not in rendered


def test_selection_is_the_smallest_cap_that_permits_the_trade(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(handle_id="h-hot-1", label="hot-1"), policy(per_trade="500"))
    store.register(
        handle(handle_id="h-cold-1", label="cold-1"), policy(label="Cold", per_trade="50")
    )

    chosen = store.select(OWNER, chain="solana", token=SOLANA_TOKEN, notional_usd=Decimal("25"))
    assert chosen is not None
    assert chosen.handle.handle_id == "h-cold-1"

    larger = store.select(OWNER, chain="solana", token=SOLANA_TOKEN, notional_usd=Decimal("75"))
    assert larger is not None
    assert larger.handle.handle_id == "h-hot-1"


def test_a_token_allow_list_picks_the_identity_that_names_it(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(handle_id="h-hot-1"), policy(tokens=(SOLANA_TOKEN,)))
    store.register(
        handle(handle_id="h-meme-1", label="meme-1"),
        policy(label="Meme only", tokens=(OTHER_TOKEN,)),
    )

    assert (
        store.select(
            OWNER, chain="solana", token=SOLANA_TOKEN, notional_usd=Decimal("10")
        ).handle.handle_id
        == "h-hot-1"
    )  # type: ignore[union-attr]
    assert (
        store.select(
            OWNER, chain="solana", token=OTHER_TOKEN, notional_usd=Decimal("10")
        ).handle.handle_id
        == "h-meme-1"
    )  # type: ignore[union-attr]


def test_an_order_past_every_policy_selects_nothing(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(), policy(per_trade="100"))
    assert (
        store.select(OWNER, chain="solana", token=SOLANA_TOKEN, notional_usd=Decimal("101")) is None
    )
    assert (
        store.select(OWNER, chain="solana", token=SOLANA_TOKEN, notional_usd=Decimal("0")) is None
    )
    assert store.select(OWNER, chain="evm", token=SOLANA_TOKEN, notional_usd=Decimal("10")) is None


def test_a_disabled_identity_is_not_selected_and_can_be_enabled(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(), policy(enabled=False))
    assert (
        store.select(OWNER, chain="solana", token=SOLANA_TOKEN, notional_usd=Decimal("10")) is None
    )
    enabled = store.enable(OWNER, "h-hot-1", enabled=True)
    assert enabled.policy.enabled is True
    assert store.select(OWNER, chain="solana", token=SOLANA_TOKEN, notional_usd=Decimal("10"))


def test_registering_the_same_key_again_updates_only_its_policy(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(), policy(label="Main hot"))
    updated = store.register(handle(), policy(label="Renamed", per_trade="25"))
    assert updated.policy.label == "Renamed"
    assert len(store.identities(OWNER)) == 1


def test_a_handle_cannot_change_the_key_or_owner_behind_it(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(), policy())
    with pytest.raises(IdentityError):
        store.register(handle(label="another-key"), policy())
    with pytest.raises(IdentityError):
        store.register(handle(owner=OTHER), policy())
    with pytest.raises(IdentityError):
        store.register(
            handle(address="Other1111111111111111111111111111111111111"), policy()
        )


def test_another_owner_cannot_enable_your_identity(tmp_path) -> None:
    store = IdentityStore(tmp_path / "identities.json")
    store.register(handle(), policy())
    with pytest.raises(IdentityError):
        store.enable(OTHER, "h-hot-1", enabled=False)


def test_an_unknown_or_tampered_file_is_refused(tmp_path) -> None:
    path = tmp_path / "identities.json"
    path.write_text("not json")
    with pytest.raises(IdentityStoreError):
        IdentityStore(path).identities(OWNER)

    path.write_text(json.dumps({"version": 99, "identities": []}))
    with pytest.raises(IdentityStoreError):
        IdentityStore(path).identities(OWNER)

    path.write_text(
        json.dumps(
            {
                "version": 1,
                "identities": [
                    {
                        "handle": {
                            "handle_id": "h1",
                            "owner": OWNER,
                            "custody": "local_vault",
                            "chain": "solana",
                            "address": "Wallet11111111111111111111111111111111111111",
                            "fingerprint": "not-a-hash",
                        },
                        "policy": policy().to_dict(),
                    }
                ],
            }
        )
    )
    with pytest.raises(IdentityError):
        IdentityStore(path).identities(OWNER)
