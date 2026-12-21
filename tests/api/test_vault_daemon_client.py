# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API relays to the vault daemon and receives a signature, never a key.

The daemon runs for real over a unix socket; its signer is a test-only transport that
answers with an HMAC over an obvious byte pattern. The client under test is the API's
own, so these cases pin the whole boundary: the per-start secret is required and never
printed, a request is authenticated, a mismatched approval is refused before the signer,
and no answer or formatter output carries key material.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import SecretStr

from ezchain_api.config import Settings
from ezchain_api.observability import access_log
from ezchain_api.services.vault_daemon import (
    VaultDaemonClient,
    VaultDaemonConfigRefused,
    VaultDaemonRefused,
    VaultDaemonSigner,
)
from ezchain_core import (
    CUSTODY_HARDWARE,
    CUSTODY_WATCH,
    TRANSACTION_APPROVAL_MISMATCH,
    VAULT_WATCH_ONLY,
    ApprovedIntent,
    KeyHandle,
    PreparedTransaction,
    TransactionPayload,
    encode_transaction,
)
from ezchain_executor import (
    PublicAccount,
    SignerSignature,
    SigningRefused,
    VaultDaemon,
    VaultDaemonServer,
)

CHAIN = "solana"
CLUSTER = "devnet"
TOKEN = "Mint1111111111111111111111111111111111111111"
WALLET = "Wallet11111111111111111111111111111111111111"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
ALICE = "user:alice"
BOB = "user:bob"
HANDLE_ID = "h-api-signing-1"

# Obvious test-only constants: a 32-byte secret and a byte pattern, never a real key.
DAEMON_SECRET = b"test-only-api-daemon-secret-0001"
OPERATOR_SECRET = b"test-only-operator-secret-000001"
WRONG_SECRET = b"test-only-api-daemon-secret-0002"
TEST_ONLY_KEY = b"ezchain-test-only-api-signing-key-0001"
FINGERPRINT = hashlib.sha256(TEST_ONLY_KEY).hexdigest()


class FakeTransport:
    """The daemon's signer: HMAC over the test-only key and the payload it was given."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, bytes]] = []

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        self.calls.append((handle_id, payload))
        return SignerSignature(
            signature=hmac.new(TEST_ONLY_KEY, payload, hashlib.sha256).digest(),
            fingerprint=FINGERPRINT,
        )


def handle(*, owner: str = ALICE, custody: str = CUSTODY_HARDWARE) -> KeyHandle:
    return KeyHandle(
        handle_id=HANDLE_ID,
        owner=owner,
        custody=custody,  # type: ignore[arg-type]
        chain=CHAIN,
        address=WALLET,
        fingerprint=FINGERPRINT,
    )


def approved(*, actor: str | None = ALICE) -> ApprovedIntent:
    return ApprovedIntent(
        chain=CHAIN,
        cluster=CLUSTER,
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient=WALLET,
        program_id=PROGRAM,
        idempotency_key="api-sign-1",
        actor=actor,
    )


def prepared(value: ApprovedIntent | None = None) -> PreparedTransaction:
    approved_value = value or approved()
    payload = TransactionPayload(
        cluster=approved_value.cluster,
        program_id=approved_value.program_id,
        mint=approved_value.mint,
        side=approved_value.side,
        amount=approved_value.amount,
        min_out=approved_value.min_out,
        recipient=approved_value.recipient,
        idempotency_key=approved_value.idempotency_key,
    )
    return PreparedTransaction(raw=encode_transaction(payload), payload=payload)


@pytest.fixture
def daemon() -> Iterator[tuple[VaultDaemon, FakeTransport, Path]]:
    """A real daemon on a short unix socket path, and the directory to clean up."""
    transport = FakeTransport()
    value = VaultDaemon(
        secret=DAEMON_SECRET,
        operator_secret=OPERATOR_SECRET,
        transport=transport,
        accounts={HANDLE_ID: PublicAccount(WALLET, FINGERPRINT)},
        # ADR-0055: the daemon starts locked, so these tests unlock with a test value.
        unlock=lambda handle_id, passphrase: handle_id == HANDLE_ID and passphrase == UNLOCK,
    )
    directory = Path(tempfile.mkdtemp(prefix="vd-", dir="/tmp"))
    socket_path = directory / "v.sock"
    server = VaultDaemonServer(value, socket_path=socket_path)
    server.start()
    try:
        yield value, transport, socket_path
    finally:
        server.stop()
        shutil.rmtree(directory, ignore_errors=True)


UNLOCK = "test-unlock-passphrase"  # noqa: S105 - obviously a test value


def unlocked_client(socket_path: Path) -> VaultDaemonClient:
    """A client whose daemon is unlocked, for the tests that sign."""
    operator(socket_path).unlock(handle_id=HANDLE_ID, passphrase=UNLOCK)
    return client(socket_path)


def operator(socket_path: Path) -> VaultDaemonClient:
    return client(socket_path, secret=OPERATOR_SECRET)


def client(socket_path: Path, *, secret: bytes = DAEMON_SECRET) -> VaultDaemonClient:
    return VaultDaemonClient(secret=secret, socket_path=socket_path)


# --- Configuration: one secret, one transport --------------------------------


def test_the_client_refuses_to_exist_without_a_per_start_secret(tmp_path: Path) -> None:
    with pytest.raises(VaultDaemonConfigRefused):
        VaultDaemonClient(secret=b"", socket_path=tmp_path / "v.sock")
    with pytest.raises(VaultDaemonConfigRefused):
        VaultDaemonClient(secret=b"short", socket_path=tmp_path / "v.sock")


def test_the_client_needs_exactly_one_transport(tmp_path: Path) -> None:
    with pytest.raises(VaultDaemonConfigRefused):
        VaultDaemonClient(secret=DAEMON_SECRET)
    with pytest.raises(VaultDaemonConfigRefused):
        VaultDaemonClient(
            secret=DAEMON_SECRET,
            socket_path=tmp_path / "v.sock",
            address="127.0.0.1:1",
        )


def test_the_address_transport_is_loopback_only() -> None:
    for address in ("127.0.0.1:7443", "localhost:7443", "[::1]:7443"):
        assert VaultDaemonClient(secret=DAEMON_SECRET, address=address).address == address
    for address in ("203.0.113.7:7443", "vault.example.com:7443"):
        with pytest.raises(VaultDaemonConfigRefused):
            VaultDaemonClient(secret=DAEMON_SECRET, address=address)


def test_from_settings_reads_the_secret_and_socket(tmp_path: Path) -> None:
    settings = Settings(
        vault_daemon_secret=SecretStr(DAEMON_SECRET.decode()),
        vault_daemon_socket=str(tmp_path / "v.sock"),
    )
    built = VaultDaemonClient.from_settings(settings)
    assert built.secret == DAEMON_SECRET
    assert built.socket_path == tmp_path / "v.sock"


# --- The formatter redacts the secret ----------------------------------------


def test_the_repr_and_the_access_log_redact_the_secret(tmp_path: Path) -> None:
    value = client(tmp_path / "v.sock")
    rendered = repr(value) + str(value)
    assert DAEMON_SECRET.decode() not in rendered
    assert DAEMON_SECRET.hex() not in rendered

    line = access_log(
        request_id="req-1",
        method="POST",
        route=f"/api/v1/vault/{DAEMON_SECRET.decode()}",
        status=200,
        duration_ms=1.0,
        secrets=(DAEMON_SECRET.decode(),),
    )
    serialised = json.dumps(line, sort_keys=True)
    assert DAEMON_SECRET.decode() not in serialised
    assert "[redacted]" in serialised


# --- The three operations over the real socket ------------------------------


def test_the_api_signs_through_the_daemon_and_receives_no_key(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, transport, socket_path = daemon
    signer = VaultDaemonSigner(client=unlocked_client(socket_path))

    signed = signer.sign(prepared(), approved(), handle(), unattended=False)

    assert signed.signature == hmac.new(TEST_ONLY_KEY, prepared().raw, hashlib.sha256).digest()
    assert signed.approved == approved()
    assert transport.calls == [(HANDLE_ID, prepared().raw)]
    rendered = repr(signed) + str(signed)
    assert TEST_ONLY_KEY.decode() not in rendered
    assert TEST_ONLY_KEY.hex() not in rendered


def test_the_daemon_refuses_a_transaction_the_approval_did_not_produce(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, transport, socket_path = daemon
    signer = VaultDaemonSigner(client=unlocked_client(socket_path))
    foreign = prepared(replace(approved(), mint="Mint9999999999999999999999999999999999999999"))

    with pytest.raises(VaultDaemonRefused) as refused:
        signer.client.sign_approved_transaction(HANDLE_ID, foreign, approved())
    assert refused.value.error == "not_approved"
    assert refused.value.reason == "TRANSACTION_MINT_MISMATCH"
    assert transport.calls == []


def test_a_wrong_secret_is_refused_before_the_signer(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, transport, socket_path = daemon
    with pytest.raises(VaultDaemonRefused) as refused:
        client(socket_path, secret=WRONG_SECRET).status()
    assert refused.value.error == "unauthorized"
    assert transport.calls == []


def test_status_reports_the_lock_state(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, _, socket_path = daemon
    value = client(socket_path)

    assert value.status().unlocked is False

    with pytest.raises(VaultDaemonRefused, match="unauthorized"):
        value.unlock(handle_id=HANDLE_ID, passphrase=UNLOCK)
    operator(socket_path).unlock(handle_id=HANDLE_ID, passphrase=UNLOCK)

    assert value.status().unlocked is True


def test_status_and_address_return_public_facts_only(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, _, socket_path = daemon
    value = client(socket_path)
    status = value.status()
    assert status.ready is True
    assert set(status.operations) == {
        "address_for_account",
        "lock",
        "revoke_session_scope",
        "set_session_scope",
        "sign_approved_transaction",
        "status",
        "unlock",
    }
    assert status.accounts == (HANDLE_ID,)

    account = value.address_for_account(HANDLE_ID)
    assert account.address == WALLET
    assert account.fingerprint == FINGERPRINT
    assert TEST_ONLY_KEY.decode() not in repr(account) + repr(status)


# --- The signer's own refusals happen before the daemon ----------------------


def test_the_signer_refuses_another_owners_handle(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, transport, socket_path = daemon
    signer = VaultDaemonSigner(client=unlocked_client(socket_path))

    with pytest.raises(SigningRefused):
        signer.sign(prepared(), approved(), handle(owner=BOB))
    assert transport.calls == []


def test_the_signer_refuses_a_handle_for_another_chain(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, transport, socket_path = daemon
    signer = VaultDaemonSigner(client=unlocked_client(socket_path))

    with pytest.raises(SigningRefused) as refused:
        signer.sign(prepared(), approved(), replace(handle(), chain="ethereum"))
    assert refused.value.code == TRANSACTION_APPROVAL_MISMATCH
    assert transport.calls == []


def test_the_signer_refuses_a_watch_only_handle(
    daemon: tuple[VaultDaemon, FakeTransport, Path],
) -> None:
    _, transport, socket_path = daemon
    signer = VaultDaemonSigner(client=unlocked_client(socket_path))

    with pytest.raises(SigningRefused) as refused:
        signer.sign(prepared(), approved(), handle(custody=CUSTODY_WATCH))
    assert refused.value.code == VAULT_WATCH_ONLY
    assert transport.calls == []
