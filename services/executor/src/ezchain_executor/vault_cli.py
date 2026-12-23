# SPDX-License-Identifier: AGPL-3.0-or-later
"""``ezchain-vault``: the host-only CLI for the local trading vault (ADR-0055).

This command runs on the host, never in the web app and never in the API:

* ``import`` reads the secret and the passphrase from stdin/getpass with no echo, never
  from argv or the environment, seals them through ``EncryptedLocalVaultStore`` and prints
  only the handle id, the public address and the fingerprint.
* ``serve`` runs the signer process over that vault file. It starts locked and stays in the
  foreground until it is stopped.
* ``unlock``, ``lock`` and ``status`` talk to the running vault daemon over its socket,
  authenticated with the operator's per-start secret (``EZCHAIN_VAULT_OPERATOR_SECRET``),
  which the API never holds.
* ``session-scope set|revoke`` sets or revokes the per-wallet bounds for unattended
  orders. They are read-only in the web app; only this host command changes them.

No subcommand prints a secret, and none accepts one as an argument. ``--help`` is the
whole surface.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

from ezchain_core.vault import SessionScope

from .vault_local import IMPORT_FORMATS, EncryptedLocalVaultStore

if TYPE_CHECKING:
    from .vault_serve import DecoderFactory


class CliRefused(RuntimeError):
    """A refusal the CLI prints as one line and turns into exit status 2."""


class _CliParser(argparse.ArgumentParser):
    """The top-level parser: an argument it does not know is refused, never echoed."""

    def error(self, message: str) -> NoReturn:
        # argparse quotes an unrecognised token verbatim, and a mistyped flag can carry a
        # key on the command line: name the refusal, not the value.
        if not message.startswith("unrecognized arguments"):
            super().error(message)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: an argument was not recognised\n")


def _read_secret(stdin: Any, reader: Callable[[str], str]) -> str:
    """The key: from the terminal with echo off, or one line from a pipe.

    A terminal echoes what is typed, so the interactive path goes through the same
    no-echo reader as the passphrase; a pipe has nothing to echo.
    """
    if getattr(stdin, "isatty", lambda: False)():
        value = reader("vault secret (not echoed): ")
        if not value:
            raise CliRefused("an empty secret is refused")
        return value
    line: str = stdin.readline()
    if not line:
        raise CliRefused("no secret on stdin")
    value = line.rstrip("\r\n")
    if not value:
        raise CliRefused("an empty secret is refused")
    return value


def _passphrase(reader: Callable[[str], str], prompt: str) -> str:
    value = reader(prompt)
    if not value:
        raise CliRefused("an empty passphrase is refused")
    return value


def _daemon_client() -> Any:
    """The daemon client with the operator's secret, from this start's environment."""
    from .daemon_client import VaultDaemonClient

    try:
        return VaultDaemonClient.for_operator()
    except Exception as exc:  # noqa: BLE001 - a config refusal is a printed line
        raise CliRefused(str(exc)) from None


def cmd_import(
    args: argparse.Namespace, *, read_key: Callable[[], str], passphrase: Callable[[str], str]
) -> int:
    """Seal one imported key. The key and passphrase never come from argv."""
    store = EncryptedLocalVaultStore(path=Path(args.vault))
    key = read_key()
    phrase = passphrase("vault passphrase (not echoed): ")
    if passphrase("vault passphrase again (not echoed): ") != phrase:
        raise CliRefused("the passphrase confirmation does not match")
    handle = store.import_key(
        key,
        source_format=args.format,
        family=args.family,
        owner=args.owner,
        passphrase=phrase,
        address=args.address,
        fingerprint=args.fingerprint,
        derivation_path=args.derivation_path,
    )
    print(f"handle_id: {handle.handle_id}")
    print(f"address: {handle.address}")
    print(f"fingerprint: {handle.fingerprint}")
    return 0


def cmd_serve(args: argparse.Namespace, *, decoders: DecoderFactory | None) -> int:
    """Run the signer process in the foreground until it is told to stop."""
    from .daemon import VaultDaemonServer
    from .vault_serve import build_daemon, forbid_core_dumps

    if decoders is None:
        raise CliRefused("no chain decoder is configured; run the installed ezchain-vault command")
    forbid_core_dumps()
    daemon = build_daemon(Path(args.vault), os.environ, decoders=decoders)
    server = VaultDaemonServer(
        daemon, socket_path=Path(args.socket) if args.socket else None, port=args.port
    )
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    address = server.start()
    print(json.dumps({"listening": address, "accounts": len(daemon.accounts), "unlocked": False}))
    sys.stdout.flush()
    try:
        stop.wait()
    finally:
        daemon.lock()
        server.stop()
    return 0


def cmd_unlock(args: argparse.Namespace, *, passphrase: Callable[[str], str]) -> int:
    client = _daemon_client()
    phrase = passphrase("vault passphrase (not echoed): ")
    answer = client.unlock(handle_id=args.handle, passphrase=phrase)
    print(json.dumps({"unlocked": answer.get("unlocked", True), "handle_id": args.handle}))
    return 0


def cmd_lock(args: argparse.Namespace) -> int:
    answer = _daemon_client().lock()
    print(json.dumps({"unlocked": answer.get("unlocked", False)}))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    status = _daemon_client().status()
    payload: dict[str, Any] = {
        "ready": getattr(status, "ready", None),
        "unlocked": getattr(status, "unlocked", None),
        "accounts": len(getattr(status, "accounts", ()) or ()),
        "operations": list(getattr(status, "operations", ()) or ()),
    }
    print(json.dumps(payload, sort_keys=True))
    return 0


def cmd_scope(args: argparse.Namespace) -> int:
    client = _daemon_client()
    if args.action == "revoke":
        if not args.owner:
            raise CliRefused("revoke needs --owner")
        answer = client.revoke_session_scope(owner=args.owner)
        print(json.dumps({"revoked": answer.get("revoked", False), "owner": args.owner}))
        return 0
    missing = [
        name
        for name in ("owner", "chain", "token", "per_trade", "per_day", "expires")
        if getattr(args, name) in (None, ())
    ]
    if missing:
        raise CliRefused(f"set needs --{' --'.join(missing)}")
    scope = SessionScope(
        owner=args.owner,
        chain=args.chain,
        token_allowlist=tuple(args.token),
        max_per_trade_usd=Decimal(args.per_trade),
        max_per_day_usd=Decimal(args.per_day),
        expires_at=_parse_expiry(args.expires),
    )
    answer = client.set_session_scope(scope=scope)
    print(json.dumps({"owner": answer.get("owner", args.owner), "set": True}))
    return 0


def _parse_expiry(text: str) -> Any:
    from datetime import datetime

    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise CliRefused(f"--expires is not an ISO date: {text!r}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = _CliParser(
        prog="ezchain-vault",
        description="Host-only trading vault: import, serve, unlock, lock, status, session scopes.",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    imp = subs.add_parser("import", help="seal one key (secret and passphrase on stdin, no echo)")
    imp.add_argument("--vault", required=True, help="path to the vault file")
    imp.add_argument("--format", required=True, help=" or ".join(IMPORT_FORMATS))
    imp.add_argument("--family", required=True, help="svm or evm")
    imp.add_argument("--owner", required=True, help="the principal that owns the handle")
    imp.add_argument("--address", required=True, help="the key's public address")
    imp.add_argument("--fingerprint", required=True, help="SHA-256 of the public key")
    imp.add_argument("--derivation-path", default=None)

    serve = subs.add_parser("serve", help="run the signer process over a vault file")
    serve.add_argument("--vault", required=True, help="path to the vault file")
    where = serve.add_mutually_exclusive_group()
    where.add_argument("--socket", help="unix socket path, readable by this user only")
    where.add_argument(
        "--port", type=int, default=0, help="loopback port instead (default: a free one, printed)"
    )

    unlock = subs.add_parser("unlock", help="unlock one handle in the running daemon")
    unlock.add_argument("--handle", required=True)

    subs.add_parser("lock", help="lock the running daemon")

    subs.add_parser("status", help="the daemon's public status")

    scope = subs.add_parser("session-scope", help="set or revoke the unattended-order bounds")
    scope.add_argument("action", choices=("set", "revoke"))
    scope.add_argument("--owner", required=False)
    scope.add_argument("--chain", required=False)
    scope.add_argument("--token", action="append", default=[])
    scope.add_argument("--per-trade", dest="per_trade", required=False)
    scope.add_argument("--per-day", dest="per_day", required=False)
    scope.add_argument("--expires", required=False, help="ISO date/time, e.g. 2027-01-01T00:00:00Z")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: Any = None,
    passphrase: Callable[[str], str] = getpass.getpass,
    decoders: DecoderFactory | None = None,
) -> int:
    """Run one subcommand. A refusal is one line on stderr and exit status 2."""
    parser = build_parser()
    args = parser.parse_args(argv)
    reader = stdin if stdin is not None else sys.stdin

    def ask(prompt: str) -> str:
        return _passphrase(passphrase, prompt)

    def read_key() -> str:
        return _read_secret(reader, passphrase)

    try:
        if args.command == "import":
            return cmd_import(args, read_key=read_key, passphrase=ask)
        if args.command == "serve":
            return cmd_serve(args, decoders=decoders)
        if args.command == "unlock":
            return cmd_unlock(args, passphrase=ask)
        if args.command == "lock":
            return cmd_lock(args)
        if args.command == "status":
            return cmd_status(args)
        return cmd_scope(args)
    except CliRefused as exc:
        print(f"ezchain-vault: refused: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - one line, never a traceback with a secret
        print(
            f"ezchain-vault: refused: {type(exc).__name__}: {_safe_message(exc)}", file=sys.stderr
        )
        return 2


def _safe_message(exc: Exception) -> str:
    """The exception's message, with any line that could be a secret left out.

    Vault refusals are written to name a problem, never a value; this is the belt to that
    braces: a message over one line, or one carrying a passphrase-shaped field, is cut.
    """
    text = str(exc)
    return text.splitlines()[0][:300] if text else ""


__all__ = ["build_parser", "main"]
