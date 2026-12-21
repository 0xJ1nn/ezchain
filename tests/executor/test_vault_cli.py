# SPDX-License-Identifier: AGPL-3.0-or-later
"""The vault daemon's lock lifecycle and the ``ezchain-vault`` CLI (L8, ADR-0055).

The secret is an obviously-invalid test constant. No test here touches a real key, and
every test that captures output greps it for the secret.
"""

from __future__ import annotations

import io
import json
import shutil
import tempfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from ezchain_executor.daemon import (
    DAEMON_SECRET_ENV,
    IDLE_MINUTES_ENV,
    OPERATIONS,
    OPERATOR_OPERATIONS,
    OPERATOR_SECRET_ENV,
    DaemonConfigRefused,
    PublicAccount,
    VaultDaemon,
    VaultDaemonServer,
    request_body,
)
from ezchain_executor.vault import SignerSignature
from ezchain_executor.vault_cli import main

SECRET = b"test-daemon-secret-0123456789abcdef"  # noqa: S105 - obviously a test value
# A test-only 64-byte Solana secret in base58 (obviously invalid as a real key: it is
# one repeated byte) whose only job is to be a secret that must never be printed.
TEST_KEY_SECRET = "2" * 88  # noqa: S105
OPERATOR_SECRET = b"test-operator-secret-0123456789abcdef"  # noqa: S105 - a test value
ENV = {DAEMON_SECRET_ENV: SECRET.decode(), OPERATOR_SECRET_ENV: OPERATOR_SECRET.decode()}
NOW = datetime(2026, 12, 1, tzinfo=UTC)
HANDLE = "h-test"
ADDRESS = "Wallet111111111111111111111111111111111111111"
FINGERPRINT = "ab" * 32


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Transport:
    """A signer that answers with one fixed signature, and counts its calls."""

    def __init__(self) -> None:
        self.calls = 0
        self.handles: list[str] = []

    def sign(self, handle_id: str, raw: bytes) -> SignerSignature:
        self.calls += 1
        self.handles.append(handle_id)
        return SignerSignature(fingerprint=FINGERPRINT, signature=b"\x01" * 64)


def daemon(
    *,
    clock: Clock | None = None,
    idle_seconds: float = 1800.0,
    audit: Any = None,
    transport: Any = None,
) -> VaultDaemon:
    from ezchain_executor.daemon import PublicAccount

    return VaultDaemon(
        secret=SECRET,
        operator_secret=OPERATOR_SECRET,
        now=lambda: NOW,
        transport=transport or Transport(),
        accounts={HANDLE: PublicAccount(address=ADDRESS, fingerprint=FINGERPRINT)},
        clock=clock or Clock(),
        idle_seconds=idle_seconds,
        unlock=lambda handle_id, passphrase: passphrase == "correct horse",
        audit=audit,
    )


def call(vault: VaultDaemon, op: str, **fields: Any) -> dict[str, Any]:
    """One request with the secret its real caller holds: the operator's or the API's."""
    body = request_body(op, **fields)
    auth = vault.operator_auth_for(body) if op in OPERATOR_OPERATIONS else vault.auth_for(body)
    return vault.handle_request({"auth": auth, "body": body})


def sign_body(**fields: Any) -> dict[str, Any]:
    import base64

    from ezchain_core import encode_transaction
    from ezchain_core.signing import TransactionPayload

    approved = replace(approved_intent(), **fields.get("approved", {}))
    payload = TransactionPayload(
        cluster=approved.cluster,
        program_id=approved.program_id,
        mint=approved.mint,
        side=approved.side,
        amount=approved.amount,
        min_out=approved.min_out,
        recipient=approved.recipient,
        idempotency_key=approved.idempotency_key,
    )
    return {
        "handle_id": HANDLE,
        "prepared": base64.b64encode(encode_transaction(payload)).decode("ascii"),
        "approved": approved_body(approved),
        "nonce": fields.get("nonce", "n-1"),
        "unattended": fields.get("unattended", False),
        "notional_usd": fields.get("notional_usd"),
    }


def approved_intent() -> Any:
    from ezchain_core import ApprovedIntent

    return ApprovedIntent(
        chain="solana",
        cluster="devnet",
        mint="Mint1111111111111111111111111111111111111111",
        side="buy",
        amount=Decimal("1"),
        min_out=Decimal("0"),
        recipient="Recipient1111111111111111111111111111111111",
        program_id="JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
        idempotency_key="k-1",
    )


def approved_body(approved: Any) -> dict[str, Any]:
    # The daemon's own decoder is the authority on the body shape: it reads these names.
    body = {
        "chain": approved.chain,
        "cluster": approved.cluster,
        "mint": approved.mint,
        "side": approved.side,
        "amount": str(approved.amount),
        "min_out": str(approved.min_out),
        "recipient": approved.recipient,
        "program_id": approved.program_id,
        "idempotency_key": approved.idempotency_key,
        "actor": approved.actor,
    }
    return body


def test_the_daemon_starts_locked() -> None:
    vault = daemon()

    status = call(vault, "status")

    assert status["unlocked"] is False


def test_a_sign_while_locked_is_refused_before_the_signer() -> None:
    transport = Transport()
    vault = daemon(transport=transport)

    answer = call(vault, "sign_approved_transaction", **sign_body())

    assert answer["error"] == "VAULT_LOCKED"
    assert transport.calls == 0


def test_unlock_then_sign() -> None:
    transport = Transport()
    vault = daemon(transport=transport)

    unlocked = call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-u")
    answer = call(vault, "sign_approved_transaction", **sign_body())

    assert unlocked["ok"] is True
    assert answer.get("ok") is True
    assert transport.calls == 1


def test_an_unlock_authorises_only_the_handle_it_authenticated() -> None:
    transport = Transport()
    vault = replace(
        daemon(transport=transport),
        accounts={
            "h-a": PublicAccount(address=ADDRESS, fingerprint=FINGERPRINT),
            "h-b": PublicAccount(address=ADDRESS, fingerprint=FINGERPRINT),
        },
        unlock=lambda handle_id, passphrase: passphrase == f"pass-{handle_id}",
    )

    assert call(vault, "unlock", handle_id="h-a", passphrase="pass-h-a", nonce="n-a")["ok"] is True
    refused = call(
        vault, "sign_approved_transaction", **{**sign_body(), "handle_id": "h-b", "nonce": "n-b"}
    )
    assert refused["error"] == "VAULT_LOCKED"
    assert transport.calls == 0

    call(vault, "unlock", handle_id="h-b", passphrase="pass-h-b", nonce="n-c")
    assert (
        call(
            vault,
            "sign_approved_transaction",
            **{**sign_body(), "handle_id": "h-b", "nonce": "n-d"},
        )["ok"]
        is True
    )
    assert transport.handles == ["h-b"]
    assert (
        call(
            vault,
            "sign_approved_transaction",
            **{**sign_body(), "handle_id": "h-a", "nonce": "n-e"},
        )["error"]
        == "VAULT_LOCKED"
    )


def test_an_idle_interval_must_be_finite() -> None:
    for minutes in ("nan", "inf"):
        with pytest.raises(DaemonConfigRefused, match=IDLE_MINUTES_ENV):
            VaultDaemon.from_env(
                Transport(),
                environ={**ENV, IDLE_MINUTES_ENV: minutes},
            )
    for seconds in (float("nan"), float("inf")):
        with pytest.raises(DaemonConfigRefused, match=IDLE_MINUTES_ENV):
            replace(daemon(), idle_seconds=seconds)


def test_from_env_carries_the_unlock_verifier() -> None:
    vault = VaultDaemon.from_env(
        Transport(),
        accounts={HANDLE: PublicAccount(address=ADDRESS, fingerprint=FINGERPRINT)},
        unlock=lambda handle_id, passphrase: passphrase == "correct horse",
        environ=ENV,
    )

    assert (
        call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-1")["ok"]
        is True
    )


def test_a_wrong_passphrase_is_refused_and_keeps_the_vault_locked() -> None:
    vault = daemon()

    answer = call(vault, "unlock", handle_id=HANDLE, passphrase="wrong", nonce="n-w")

    assert answer["error"] == "unauthorized"
    assert call(vault, "status")["unlocked"] is False


def test_an_idle_unlock_locks_itself_and_then_refuses_a_sign() -> None:
    clock = Clock()
    audit: list[dict[str, Any]] = []
    vault = daemon(clock=clock, idle_seconds=60.0, audit=audit.append)

    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-i")
    clock.now += 61.0

    assert call(vault, "status")["unlocked"] is False
    assert call(vault, "sign_approved_transaction", **sign_body())["error"] == "VAULT_LOCKED"
    assert any(row["event"] == "auto_lock" for row in audit)


def test_a_sign_refreshes_the_idle_timer() -> None:
    clock = Clock()
    vault = daemon(clock=clock, idle_seconds=60.0)

    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-1")
    clock.now += 50.0
    # A fresh nonce per request: the daemon refuses a replayed one.
    assert call(vault, "sign_approved_transaction", **sign_body(nonce="n-2"))["ok"] is True
    clock.now += 50.0

    assert call(vault, "status")["unlocked"] is True


def test_lock_is_immediate() -> None:
    vault = daemon()
    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-1")

    assert call(vault, "lock")["unlocked"] is False
    assert call(vault, "status")["unlocked"] is False


def test_a_scope_is_set_from_the_host_and_revoked() -> None:
    audit: list[dict[str, Any]] = []
    vault = daemon(audit=audit.append)
    scope = {
        "owner": "user-1",
        "chain": "solana",
        "token_allowlist": ["Mint1111111111111111111111111111111111111111"],
        "max_per_trade_usd": "50",
        "max_per_day_usd": "100",
        "expires_at": "2027-01-01T00:00:00+00:00",
    }

    set_answer = call(vault, "set_session_scope", scope=scope, nonce="n-s")
    status = call(vault, "status")
    revoke = call(vault, "revoke_session_scope", owner="user-1", nonce="n-r")

    assert set_answer["ok"] is True
    assert status["scopes"] == ["user-1"]
    assert revoke["revoked"] is True
    assert [row["event"] for row in audit] == ["scope_set", "scope_revoked"]


def test_a_malformed_scope_is_refused() -> None:
    vault = daemon()

    answer = call(vault, "set_session_scope", scope={"owner": "x"}, nonce="n-x")

    assert answer["error"] == "bad_request"


def test_an_audit_line_never_carries_the_passphrase() -> None:
    audit: list[dict[str, Any]] = []
    vault = daemon(audit=audit.append)

    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-1")

    printed = json.dumps(audit)
    assert "correct horse" not in printed
    assert SECRET.decode() not in printed


# --- who may ask for what -----------------------------------------------------------------


def test_the_api_secret_cannot_unlock_or_change_a_scope() -> None:
    vault = daemon()

    for op in OPERATOR_OPERATIONS:
        body = request_body(op, handle_id=HANDLE, passphrase="correct horse", nonce=f"n-{op}")
        answer = vault.handle_request({"auth": vault.auth_for(body), "body": body})
        assert answer == {"ok": False, "error": "unauthorized"}
    assert call(vault, "status")["unlocked"] is False


def test_the_two_secrets_are_required_and_must_differ() -> None:
    with pytest.raises(DaemonConfigRefused, match=OPERATOR_SECRET_ENV):
        VaultDaemon.from_env(Transport(), environ={DAEMON_SECRET_ENV: SECRET.decode()})
    with pytest.raises(DaemonConfigRefused, match=OPERATOR_SECRET_ENV):
        replace(daemon(), operator_secret=SECRET)
    with pytest.raises(DaemonConfigRefused, match=OPERATOR_SECRET_ENV):
        replace(daemon(), operator_secret=b"short")


def test_the_repr_carries_neither_secret() -> None:
    printed = repr(daemon())

    assert SECRET.decode() not in printed
    assert OPERATOR_SECRET.decode() not in printed


def test_each_wrong_passphrase_makes_the_next_attempt_wait_longer() -> None:
    clock = Clock()
    vault = daemon(clock=clock)

    def attempt(passphrase: str, nonce: str) -> dict[str, Any]:
        return call(vault, "unlock", handle_id=HANDLE, passphrase=passphrase, nonce=nonce)

    assert attempt("wrong", "n-1")["error"] == "unauthorized"
    assert attempt("correct horse", "n-2")["error"] == "unlock_throttled"
    clock.now += 2.0
    assert attempt("wrong", "n-3")["error"] == "unauthorized"
    clock.now += 2.0
    assert attempt("correct horse", "n-4")["error"] == "unlock_throttled"
    clock.now += 2.0
    assert attempt("correct horse", "n-5")["ok"] is True
    assert vault.state.failed_unlocks == 0


def test_every_way_of_locking_makes_the_signer_forget_its_key() -> None:
    clock = Clock()
    forgotten: list[float] = []
    vault = replace(
        daemon(clock=clock, idle_seconds=60.0), on_lock=lambda: forgotten.append(clock.now)
    )
    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-1")
    forgotten.clear()

    call(vault, "lock")
    assert len(forgotten) == 1

    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-2")
    forgotten.clear()
    clock.now += 61.0
    vault.lock_if_idle()
    assert len(forgotten) == 1


# --- session scopes bound what is signed unattended ---------------------------------------


def scoped(**overrides: Any) -> tuple[VaultDaemon, Transport]:
    transport = Transport()
    vault = daemon(transport=transport)
    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-unlock")
    scope = {
        "owner": "user-1",
        "chain": "solana",
        "token_allowlist": [approved_intent().mint],
        "max_per_trade_usd": "50",
        "max_per_day_usd": "100",
        "expires_at": (NOW + timedelta(days=1)).isoformat(),
        **overrides,
    }
    assert call(vault, "set_session_scope", scope=scope, nonce="n-scope")["ok"] is True
    return vault, transport


def sign_unattended(
    vault: VaultDaemon, nonce: str, usd: str | None = "40", **approved: Any
) -> dict[str, Any]:
    body = sign_body(
        nonce=nonce, unattended=True, notional_usd=usd, approved={"actor": "user-1", **approved}
    )
    return call(vault, "sign_approved_transaction", **body)


def test_an_order_that_does_not_say_a_person_approved_it_needs_a_scope() -> None:
    transport = Transport()
    vault = daemon(transport=transport)
    call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-unlock")
    body = sign_body(nonce="n-1")
    del body["unattended"]

    answer = call(vault, "sign_approved_transaction", **body)

    assert answer["reason"] == "VAULT_APPROVAL_DENIED"
    assert transport.calls == 0


def test_an_unattended_order_is_held_to_the_trade_and_day_caps() -> None:
    vault, transport = scoped()

    assert sign_unattended(vault, "n-1", "51")["reason"] == "VAULT_APPROVAL_DENIED"
    assert sign_unattended(vault, "n-2", "50")["ok"] is True
    assert sign_unattended(vault, "n-3", "50")["ok"] is True
    assert sign_unattended(vault, "n-4", "1")["reason"] == "VAULT_APPROVAL_DENIED"
    assert transport.calls == 2


def test_setting_a_scope_again_does_not_refund_what_was_spent_today() -> None:
    vault, _ = scoped()
    assert sign_unattended(vault, "n-1", "50")["ok"] is True
    assert sign_unattended(vault, "n-2", "50")["ok"] is True
    again = {
        "owner": "user-1",
        "chain": "solana",
        "token_allowlist": [approved_intent().mint],
        "max_per_trade_usd": "50",
        "max_per_day_usd": "100",
        "expires_at": (NOW + timedelta(days=1)).isoformat(),
    }

    assert call(vault, "set_session_scope", scope=again, nonce="n-again")["ok"] is True

    assert sign_unattended(vault, "n-3", "1")["reason"] == "VAULT_APPROVAL_DENIED"


def test_an_unattended_exit_passes_the_caps_and_spends_nothing() -> None:
    vault, _ = scoped()

    assert sign_unattended(vault, "n-1", "5000", side="sell")["ok"] is True
    assert vault.state.scopes["user-1"].spent_today_usd == 0


@pytest.mark.parametrize(
    ("overrides", "approved", "usd"),
    [
        ({}, {}, None),
        ({}, {"actor": "user-2"}, "1"),
        ({}, {"actor": None}, "1"),
        ({}, {"mint": "Mint9999999999999999999999999999999999999999"}, "1"),
        ({"chain": "base"}, {}, "1"),
        ({"expires_at": (NOW - timedelta(seconds=1)).isoformat()}, {}, "1"),
        ({"expires_at": (NOW - timedelta(seconds=1)).isoformat()}, {"side": "sell"}, "1"),
    ],
)
def test_an_unattended_order_outside_its_scope_never_reaches_the_signer(
    overrides: dict[str, Any], approved: dict[str, Any], usd: str | None
) -> None:
    vault, transport = scoped(**overrides)

    assert sign_unattended(vault, "n-1", usd, **approved)["error"] == "not_approved"
    assert transport.calls == 0


def test_a_scope_needs_an_expiry_with_a_time_zone() -> None:
    vault = daemon()
    scope = {
        "owner": "user-1",
        "chain": "solana",
        "token_allowlist": [approved_intent().mint],
        "max_per_trade_usd": "50",
        "max_per_day_usd": "100",
        "expires_at": "2027-01-01T00:00:00",
    }

    assert call(vault, "set_session_scope", scope=scope, nonce="n-1")["error"] == "bad_request"


# --- the CLI ------------------------------------------------------------------------------


def test_import_prints_only_public_facts_and_no_secret(tmp_path, capsys) -> None:
    vault_path = tmp_path / "vault.json"
    argv = [
        "import",
        "--vault",
        str(vault_path),
        "--format",
        "solana_base58",
        "--family",
        "svm",
        "--owner",
        "user-1",
        "--address",
        ADDRESS,
        "--fingerprint",
        FINGERPRINT,
    ]

    code = main(
        argv, stdin=io.StringIO(TEST_KEY_SECRET + "\n"), passphrase=lambda _prompt: "a passphrase"
    )

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "handle_id:" in captured.out
    assert TEST_KEY_SECRET not in captured.out + captured.err
    assert "a passphrase" not in captured.out + captured.err


def test_import_refuses_an_empty_passphrase(tmp_path, capsys) -> None:
    code = main(
        [
            "import",
            "--vault",
            str(tmp_path / "vault.json"),
            "--format",
            "solana_base58",
            "--family",
            "svm",
            "--owner",
            "user-1",
            "--address",
            ADDRESS,
            "--fingerprint",
            FINGERPRINT,
        ],
        stdin=io.StringIO(TEST_KEY_SECRET + "\n"),
        passphrase=lambda _prompt: "",
    )

    assert code == 2
    assert "refused" in capsys.readouterr().err


def test_a_secret_in_argv_is_not_an_argument(capsys) -> None:
    with pytest.raises(SystemExit):
        main(["import", "--secret", TEST_KEY_SECRET])
    # argparse prints usage, never the value it refused.
    assert TEST_KEY_SECRET not in capsys.readouterr().err


def import_argv(vault_path: Any) -> list[str]:
    return [
        "import",
        "--vault",
        str(vault_path),
        "--format",
        "solana_base58",
        "--family",
        "svm",
        "--owner",
        "user-1",
        "--address",
        ADDRESS,
        "--fingerprint",
        FINGERPRINT,
    ]


class Terminal:
    """A stdin stand-in that reports itself as a terminal and refuses an echoing read."""

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        raise AssertionError("a terminal read would echo the secret")


def test_import_reads_the_secret_from_a_terminal_with_no_echo(tmp_path, capsys) -> None:
    prompts: list[str] = []

    def reader(prompt: str) -> str:
        prompts.append(prompt)
        return TEST_KEY_SECRET if "secret" in prompt else "a passphrase"

    code = main(import_argv(tmp_path / "vault.json"), stdin=Terminal(), passphrase=reader)

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert prompts[0].startswith("vault secret")
    assert TEST_KEY_SECRET not in captured.out + captured.err


def test_import_asks_for_the_passphrase_twice(tmp_path, capsys) -> None:
    answers = iter(["a passphrase", "a passphras"])

    code = main(
        import_argv(tmp_path / "vault.json"),
        stdin=io.StringIO(TEST_KEY_SECRET + "\n"),
        passphrase=lambda _prompt: next(answers),
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "refused" in captured.err
    assert not (tmp_path / "vault.json").exists()


def test_status_prints_the_daemons_lock_state(monkeypatch, capsys) -> None:
    vault = daemon()
    directory = Path(tempfile.mkdtemp(prefix="vd-", dir="/tmp"))
    socket_path = directory / "v.sock"
    server = VaultDaemonServer(vault, socket_path=socket_path)
    server.start()
    try:
        monkeypatch.setenv(OPERATOR_SECRET_ENV, OPERATOR_SECRET.decode())
        monkeypatch.setenv("EZCHAIN_VAULT_DAEMON_SOCKET", str(socket_path))
        assert main(["status"], stdin=io.StringIO(""), passphrase=lambda _prompt: "x") == 0
        locked = json.loads(capsys.readouterr().out)
        call(vault, "unlock", handle_id=HANDLE, passphrase="correct horse", nonce="n-s")
        assert main(["status"], stdin=io.StringIO(""), passphrase=lambda _prompt: "x") == 0
        unlocked = json.loads(capsys.readouterr().out)
    finally:
        server.stop()
        shutil.rmtree(directory, ignore_errors=True)

    assert locked["unlocked"] is False
    assert unlocked["unlocked"] is True


def test_an_unrecognised_argument_is_refused_without_its_value(tmp_path, capsys) -> None:
    argv = [*import_argv(tmp_path / "vault.json"), "--secret", TEST_KEY_SECRET]

    with pytest.raises(SystemExit):
        main(argv, stdin=io.StringIO(TEST_KEY_SECRET + "\n"), passphrase=lambda _prompt: "x")

    captured = capsys.readouterr()
    assert TEST_KEY_SECRET not in captured.out + captured.err


def test_every_operation_is_named() -> None:
    assert set(OPERATIONS) == {
        "address_for_account",
        "lock",
        "revoke_session_scope",
        "set_session_scope",
        "sign_approved_transaction",
        "status",
        "unlock",
    }
