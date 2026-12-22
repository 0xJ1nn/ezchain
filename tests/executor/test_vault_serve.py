# SPDX-License-Identifier: AGPL-3.0-or-later
"""``ezchain-vault serve`` as a real process: import, unlock, sign a swap, lock, stop.

Each test makes its own key, funds nothing and writes only inside its temporary folder.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ezchain_adapters.chains.solana import b58encode
from ezchain_adapters.chains.solana_swap import SolanaSwapDecoder
from ezchain_api.vault_cli import solana_decoders
from ezchain_executor.daemon import DAEMON_SECRET_ENV, OPERATOR_SECRET_ENV
from ezchain_executor.daemon_client import (
    DAEMON_SOCKET_ENV,
    VaultDaemonClient,
    VaultDaemonRefused,
)
from ezchain_executor.vault_local import (
    IMPORT_BIP39_MNEMONIC,
    IMPORT_SOLANA_BASE58,
    EncryptedLocalVaultStore,
)
from ezchain_executor.vault_serve import PRIORITY_FEE_ENV, LocalKeyTransport, build_daemon

from .test_solana_live_path import approval, built

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="unix sockets and signals")

PASSPHRASE = "TEST_ONLY passphrase"  # noqa: S105 - a test value
API_SECRET = "TEST_ONLY_api_secret_0123456789abcdef"  # noqa: S105 - a test value
HOST_SECRET = "TEST_ONLY_host_secret_0123456789abcdef"  # noqa: S105 - a test value


@dataclass
class Vault:
    path: Path
    handle_id: str
    address: str
    key: Ed25519PrivateKey


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    path = tmp_path / "vault.json"
    handle = EncryptedLocalVaultStore(path=path).import_key(
        b58encode(key.private_bytes_raw() + public),
        source_format=IMPORT_SOLANA_BASE58,
        family="svm",
        owner="user-1",
        passphrase=PASSPHRASE,
        address=b58encode(public),
        fingerprint=hashlib.sha256(public).hexdigest(),
    )
    return Vault(path, handle.handle_id, handle.address, key)


@dataclass
class Running:
    process: subprocess.Popen[str]
    socket: Path

    def client(self, secret_env: str, secret: str) -> VaultDaemonClient:
        environ = {DAEMON_SOCKET_ENV: str(self.socket), secret_env: secret}
        if secret_env == OPERATOR_SECRET_ENV:
            return VaultDaemonClient.for_operator(environ=environ)
        return VaultDaemonClient.from_env(environ=environ)


@pytest.fixture
def running(vault: Vault) -> Iterator[Running]:
    # A unix socket path has a short limit, so it gets its own short folder.
    with tempfile.TemporaryDirectory(prefix="ezv-") as folder:
        socket = Path(folder) / "s"
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from ezchain_api.vault_cli import main; raise SystemExit(main())",
                "serve",
                "--vault",
                str(vault.path),
                "--socket",
                str(socket),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**os.environ, DAEMON_SECRET_ENV: API_SECRET, OPERATOR_SECRET_ENV: HOST_SECRET},
        )
        assert process.stdout is not None
        line = process.stdout.readline()
        assert json.loads(line) == {"accounts": 1, "listening": str(socket), "unlocked": False}
        try:
            yield Running(process, socket)
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate()


def prepared_swap(vault: Vault):  # type: ignore[no-untyped-def]
    intent = approval(vault.address)
    return intent, SolanaSwapDecoder().decode(built(vault.address), intent, token_decimals=9)


def test_the_signer_process_signs_only_between_an_unlock_and_a_lock(
    vault: Vault, running: Running
) -> None:
    api = running.client(DAEMON_SECRET_ENV, API_SECRET)
    host = running.client(OPERATOR_SECRET_ENV, HOST_SECRET)
    intent, prepared = prepared_swap(vault)

    with pytest.raises(VaultDaemonRefused):
        api.sign_approved_transaction(vault.handle_id, prepared, intent, unattended=False)
    host.unlock(handle_id=vault.handle_id, passphrase=PASSPHRASE)
    signed = api.sign_approved_transaction(vault.handle_id, prepared, intent, unattended=False)
    vault.key.public_key().verify(signed.signature, prepared.raw)
    host.lock()
    with pytest.raises(VaultDaemonRefused):
        api.sign_approved_transaction(vault.handle_id, prepared, intent, unattended=False)

    running.process.send_signal(signal.SIGTERM)
    out, err = running.process.communicate(timeout=10)
    assert running.process.returncode == 0
    assert not running.socket.exists()
    for text in (out, err):
        assert PASSPHRASE not in text and API_SECRET not in text and HOST_SECRET not in text


def test_a_wrong_passphrase_unlocks_nothing(vault: Vault, running: Running) -> None:
    host = running.client(OPERATOR_SECRET_ENV, HOST_SECRET)
    with pytest.raises(VaultDaemonRefused):
        host.unlock(handle_id=vault.handle_id, passphrase="wrong")
    assert host.status().unlocked is False


def test_a_record_that_names_another_account_never_unlocks(tmp_path: Path) -> None:
    key, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    public = other.public_key().public_bytes_raw()
    path = tmp_path / "vault.json"
    store = EncryptedLocalVaultStore(path=path)
    handle = store.import_key(
        b58encode(key.private_bytes_raw()),
        source_format=IMPORT_SOLANA_BASE58,
        family="svm",
        owner="user-1",
        passphrase=PASSPHRASE,
        address=b58encode(public),
        fingerprint=hashlib.sha256(public).hexdigest(),
    )
    transport = LocalKeyTransport({record.id: record for record in store.records()})
    assert transport.unlock(handle.handle_id, PASSPHRASE) is False


def test_a_recovery_phrase_unlocks_the_account_wallets_derive_from_it(tmp_path: Path) -> None:
    """The published all-``abandon`` phrase and the address wallets show for it."""
    pytest.importorskip("mnemonic")
    from ezchain_adapters.chains.solana import b58decode

    address = "HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk"
    path = tmp_path / "vault.json"
    store = EncryptedLocalVaultStore(path=path)
    handle = store.import_key(
        " ".join(["abandon"] * 11 + ["about"]),
        source_format=IMPORT_BIP39_MNEMONIC,
        family="svm",
        owner="user-1",
        passphrase=PASSPHRASE,
        address=address,
        fingerprint=hashlib.sha256(b58decode(address)).hexdigest(),
    )
    transport = LocalKeyTransport({record.id: record for record in store.records()})
    assert transport.unlock(handle.handle_id, PASSPHRASE) is True


def test_the_process_refuses_to_start_without_a_key_or_with_a_bad_cap(
    tmp_path: Path, vault: Vault
) -> None:
    environ = {DAEMON_SECRET_ENV: API_SECRET, OPERATOR_SECRET_ENV: HOST_SECRET}
    with pytest.raises(ValueError, match="holds no key"):
        build_daemon(tmp_path / "missing.json", environ, decoders=solana_decoders)
    with pytest.raises(ValueError, match="whole number"):
        build_daemon(vault.path, {**environ, PRIORITY_FEE_ENV: "-1"}, decoders=solana_decoders)


def test_the_executor_alone_has_no_decoder_and_refuses_to_serve(
    vault: Vault, capsys: pytest.CaptureFixture[str]
) -> None:
    from ezchain_executor.vault_cli import main

    assert main(["serve", "--vault", str(vault.path)]) == 2
    assert "no chain decoder" in capsys.readouterr().err
