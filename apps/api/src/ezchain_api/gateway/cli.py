# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gateway entry point: one command starts, stops and describes the whole unit.

This module is deliberately uninterested in money authority. The executor is supervised as
its own process and is never imported here; the only facts this command reads are the
configuration document, the component state file and the applied schema revision.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Sequence

from . import services as gateway_services
from .config import GatewayConfig, GatewayConfigError, load_config, validate_bind_security
from .model import build_status
from .probes import liveness, readiness
from .supervisor import Supervisor, launch_process, terminate_process

MigrationProbe = Callable[[], str | None]


def _migration_facts() -> tuple[str | None, str | None]:
    """Read the applied revision and the head, reporting absence instead of a traceback."""
    from ..cli import _probe_applied_revision, _probe_head_revision
    from ..config import get_settings

    try:
        applied = _probe_applied_revision(get_settings().database_url)
    except Exception:  # noqa: BLE001 - a failed probe is an absence, never a leaked detail
        applied = None
    try:
        head = _probe_head_revision()
    except Exception:  # noqa: BLE001 - same: the status model reports the absence
        head = None
    return applied, head


def _resolve(
    applied_revision: MigrationProbe | None,
    head_revision: MigrationProbe | None,
) -> tuple[str | None, str | None]:
    if applied_revision is not None or head_revision is not None:
        applied = None if applied_revision is None else _safe_probe(applied_revision)
        head = None if head_revision is None else _safe_probe(head_revision)
        return applied, head
    return _migration_facts()


def _safe_probe(probe: MigrationProbe) -> str | None:
    try:
        return probe()
    except Exception:  # noqa: BLE001 - a probe failure is an unreadable fact
        return None


def run_start(config: GatewayConfig, *, watch: bool = True) -> int:
    """Bring the unit up and publish the state file the status command reads."""
    supervisor = Supervisor(config, launcher=launch_process, terminator=terminate_process)
    try:
        states = supervisor.start()
    except GatewayConfigError as exc:
        print(f"gateway: refused to start: {exc}")
        return 2
    except RuntimeError as exc:
        print(f"gateway: refused to start: {exc}")
        return 1
    failed = [state.name for state in states if state.status in {"stopped", "unreadable"}]
    if failed:
        print(f"gateway: start failed for {', '.join(failed)}")
        return 1
    print(f"gateway: started {len(states)} components")
    if watch:
        return supervisor.watch()
    return 0


def run_stop(config: GatewayConfig) -> int:
    """Stop the unit through the supervisor that started it.

    The ``gateway start`` process owns the components and restarts them when they
    exit, so stopping only the components would be undone by the watcher. The
    owning supervisor is asked to stop first, drains its components and exits;
    only when it does not is the unit stopped directly and reported as a failure.
    """
    supervisor = Supervisor(config, launcher=launch_process, terminator=terminate_process)
    owner = supervisor.stop_owner()
    states = supervisor.stop()
    if owner is False:
        print("gateway: the supervisor did not exit within the drain deadline")
        return 1
    print(f"gateway: stopped {len(states)} components")
    return 0 if all(state.readable for state in states) else 1


def run_status(config: GatewayConfig) -> int:
    """Print the read-only status model; fail when a component state cannot be read."""
    applied, head = _migration_facts()
    status = build_status(config, applied_revision=applied, head_revision=head)
    for line in status.lines():
        print(line)
    return 0 if status.ok else 1


def run_readyz(
    config: GatewayConfig,
    *,
    applied_revision: MigrationProbe | None = None,
    head_revision: MigrationProbe | None = None,
) -> int:
    """Print the readiness probe body; fail while the schema is behind the head."""
    applied, head = _resolve(applied_revision, head_revision)
    status = build_status(config, applied_revision=applied, head_revision=head, check_live=True)
    ready, body = readiness(status)
    print(json.dumps(body))
    return 0 if ready else 1


def run_healthz() -> int:
    """Print the liveness probe body."""
    print(json.dumps(liveness()))
    return 0


def run_logs(config: GatewayConfig, *, lines: int = 200) -> int:
    """Print the unit's merged log."""
    path = config.log_path
    if not path.exists():
        print(f"gateway: no log file at {path}")
        return 0
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        print(f"gateway: cannot read log: {exc}")
        return 1
    for line in content[-lines:]:
        print(line)
    return 0


def run_token(config: GatewayConfig) -> int:
    """Print the deployment token for this unit."""
    if config.token:
        print(config.token)
        return 0
    print("gateway: no token configured")
    return 1


def run_install_service(
    config: GatewayConfig,
    *,
    system: bool = False,
    activate: bool = True,
    platform: str | None = None,
) -> int:
    """Install the gateway as an OS service."""
    try:
        validate_bind_security(config)
    except GatewayConfigError as exc:
        print(f"gateway: refused to install: {exc}")
        return 2
    code, message, _path = gateway_services.install_service(
        config, platform=platform, system=system, activate=activate
    )
    print(f"gateway: {message}")
    return code


def run_uninstall_service(
    config: GatewayConfig,
    *,
    system: bool = False,
    platform: str | None = None,
) -> int:
    """Remove the gateway OS service."""
    code, message, _path = gateway_services.uninstall_service(
        config, platform=platform, system=system
    )
    print(f"gateway: {message}")
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ezchain-gateway",
        description="Run the ezCHAIN unit as one supervised command.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("start", "bring the full unit up"),
        ("stop", "bring the full unit down"),
        ("status", "report component state, bind address, TLS, mode and migration head"),
        (
            "readyz",
            "CLI readiness probe (mirrors GET /readyz): fail behind the Alembic head",
        ),
        ("healthz", "CLI liveness probe (mirrors GET /healthz): report the unit answers"),
        ("liveness", "alias for healthz"),
        ("readiness", "alias for readyz"),
        ("logs", "print the unit's merged log"),
        ("token", "print the deployment token for this unit"),
        ("install-service", "install the unit as an OS service"),
        ("uninstall-service", "remove the OS service"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--config", default=None, help="path to the one config document")
        command.add_argument("--data-dir", default=None, help="directory for state and logs")
        command.add_argument("--bind", default=None, help="listener address (host:port)")
        command.add_argument(
            "--tls",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="serve the listener over TLS; non-loopback binds require it",
        )
        command.add_argument("--tls-cert", default=None, help="TLS certificate file for the API")
        command.add_argument("--tls-key", default=None, help="TLS key file for the listener")
        command.add_argument("--mode", default=None, help="execution mode reported by status")
        if name == "logs":
            command.add_argument(
                "--lines", type=int, default=200, help="number of log lines to print"
            )
        if name in {"install-service", "uninstall-service"}:
            command.add_argument(
                "--system", action="store_true", help="use the system (not user) unit on Linux"
            )
            command.add_argument(
                "--no-activate", action="store_true", help="write the file without loading it"
            )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args: argparse.Namespace = build_parser().parse_args(argv)
    try:
        config = load_config(
            args.config,
            data_dir=args.data_dir,
            bind=args.bind,
            tls=args.tls,
            mode=args.mode,
            tls_cert=args.tls_cert,
            tls_key=args.tls_key,
            validate_security=(args.command == "start"),
        )
    except GatewayConfigError as exc:
        print(f"gateway: refused to start: {exc}")
        return 2
    if args.command == "start":
        return run_start(config)
    if args.command == "stop":
        return run_stop(config)
    if args.command == "status":
        return run_status(config)
    if args.command in {"readyz", "readiness"}:
        return run_readyz(config)
    if args.command in {"healthz", "liveness"}:
        return run_healthz()
    if args.command == "logs":
        return run_logs(config, lines=getattr(args, "lines", 200))
    if args.command == "token":
        return run_token(config)
    if args.command == "install-service":
        return run_install_service(
            config,
            system=getattr(args, "system", False),
            activate=not getattr(args, "no_activate", False),
        )
    if args.command == "uninstall-service":
        return run_uninstall_service(config, system=getattr(args, "system", False))
    return 2  # pragma: no cover - argparse rejects unknown commands
