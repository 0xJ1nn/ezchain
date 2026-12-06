# SPDX-License-Identifier: AGPL-3.0-or-later
"""CEX credentials are keychain references, and the vault allows trade operations only.

The setup warning is shown for a key that can withdraw or whose permission is unknown; it
never blocks a trade. Tests use an obviously invalid fingerprint and no real credential,
exchange, wallet or keychain.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ezchain_core import VAULT_APPROVAL_DENIED, VAULT_UNKNOWN_HANDLE
from ezchain_core.reason_codes import (
    CEX_WITHDRAWAL_PERMISSION_ENABLED,
    CEX_WITHDRAWAL_PERMISSION_UNKNOWN,
)
from ezchain_core.vault import CexCredential
from ezchain_executor import CexKeyVault, MemoryCexKeyStore
from ezchain_executor.cex_vault import VaultRefused

FINGERPRINT = "c" * 64
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def credential(can_withdraw: bool | None) -> CexCredential:
    return CexCredential(
        venue="reference-venue",
        owner="user-1",
        key_reference="keychain:v1:reference/credential-0001",
        fingerprint=FINGERPRINT,
        can_withdraw=can_withdraw,
        checked_at=NOW,
    )


@pytest.mark.parametrize(
    ("permission", "expected"),
    [
        (True, CEX_WITHDRAWAL_PERMISSION_ENABLED),
        (None, CEX_WITHDRAWAL_PERMISSION_UNKNOWN),
    ],
)
def test_setup_warns_for_withdrawal_permission(permission: bool | None, expected: str) -> None:
    vault = CexKeyVault(store=MemoryCexKeyStore())
    notices = vault.register(credential(permission))
    assert len(notices) == 1 and notices[0].code == expected


def test_setup_notice_codes_are_not_the_api_key_mint_codes() -> None:
    """A setup warning says "change the key", not "add scopes to a minted key"."""
    vault = CexKeyVault(store=MemoryCexKeyStore())
    codes = {notice.code for notice in vault.register(credential(True))}
    codes |= {notice.code for notice in vault.register(credential(None))}
    assert codes == {CEX_WITHDRAWAL_PERMISSION_ENABLED, CEX_WITHDRAWAL_PERMISSION_UNKNOWN}
    assert not codes & {"API_KEY_SCOPES_REQUIRED", "API_KEY_SCOPE_UNKNOWN"}


def test_trade_only_key_has_no_warning() -> None:
    vault = CexKeyVault(store=MemoryCexKeyStore())
    assert vault.register(credential(False)) == ()


def test_authorization_is_trade_only_and_bound_to_owner() -> None:
    vault = CexKeyVault(store=MemoryCexKeyStore())
    vault.register(credential(True))  # a warning does not block the trade path
    assert (
        vault.authorize("reference-venue", "user-1", operation="trade").fingerprint == FINGERPRINT
    )
    with pytest.raises(VaultRefused) as raised:
        vault.authorize("reference-venue", "user-2", operation="trade")
    assert raised.value.code == VAULT_UNKNOWN_HANDLE
    with pytest.raises(VaultRefused) as raised:
        vault.authorize("other-venue", "user-1", operation="trade")
    assert raised.value.code == VAULT_UNKNOWN_HANDLE


def test_non_trade_operation_refuses() -> None:
    vault = CexKeyVault(store=MemoryCexKeyStore())
    vault.register(credential(False))
    with pytest.raises(VaultRefused) as raised:
        vault.authorize("reference-venue", "user-1", operation="withdraw")  # type: ignore[arg-type]
    assert raised.value.code == VAULT_APPROVAL_DENIED


def test_credential_has_no_secret_field() -> None:
    assert set(CexCredential.__dataclass_fields__) == {
        "venue",
        "owner",
        "key_reference",
        "fingerprint",
        "can_withdraw",
        "checked_at",
    }
