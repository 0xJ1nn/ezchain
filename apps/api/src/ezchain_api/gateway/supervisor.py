# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bring the unit up as one group and tear it down through the same supervisor.

The API process hosts the engine and the market scan: those two library components run
inside the API that the supervisor launches, not inside the gateway command. Components
that need their own address space — the API, the executor and the agent runtime — are
started and reaped by this supervisor. The executor remains a separate process: money
authority never moves into the gateway, and the gateway never imports it.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from .config import TOKEN_ENV, GatewayConfig, is_loopback_bind, split_bind, validate_bind_security
from .model import (
    API_RESIDENT_COMPONENTS,
    COMPONENTS,
    PROCESS_COMPONENTS,
    ComponentState,
    process_alive,
)
from .state import read_states, write_states

Launcher = Callable[[Sequence[str], Path, dict[str, str]], int]
Terminator = Callable[[int], str]

# How long a component may take to finish in-flight work after SIGTERM. The API
# drains in-flight orders through uvicorn's own shutdown, so killing it earlier
# can cut an order the client is still waiting on.
DRAIN_SECONDS = 30.0
_POLL_SECONDS = 0.5
# How long a stop request waits for the owning supervisor to drain every
# process component at its own drain deadline and exit.
STOP_WAIT_SECONDS = DRAIN_SECONDS * len(PROCESS_COMPONENTS) + 15.0


def child_environment(config: GatewayConfig) -> dict[str, str]:
    """The environment a component is started with, including the API token.

    A unit bound off loopback always runs the API as ``prod``, whatever the installing
    shell exported: the tokenless development fallback must never apply to a listener a
    network can reach.
    """
    environment = dict(os.environ)
    if config.token:
        environment[TOKEN_ENV] = config.token
    if not is_loopback_bind(config.bind):
        environment["EZCHAIN_ENVIRONMENT"] = "prod"
    return environment


def commands_for(config: GatewayConfig) -> dict[str, tuple[str, ...]]:
    """The process-backed components and the argv that starts each one."""
    host, port = split_bind(config.bind)
    api: list[str] = [
        sys.executable,
        "-m",
        "uvicorn",
        "ezchain_api.main:app",
        "--host",
        host,
        "--port",
        port,
    ]
    if config.tls and config.tls_cert and config.tls_key:
        api += [
            "--ssl-certfile",
            str(config.tls_cert),
            "--ssl-keyfile",
            str(config.tls_key),
        ]
    return {
        "api": tuple(api),
        "executor": (sys.executable, "-m", "ezchain_api.gateway.resident", "ezchain_executor"),
        "agent-runtime": (
            sys.executable,
            "-m",
            "ezchain_api.gateway.resident",
            "ezchain_agent_runtime",
        ),
    }


def launch_process(command: Sequence[str], log_path: Path, environment: dict[str, str]) -> int:
    """Start one component with its stdout and stderr merged into the unit's log."""
    with log_path.open("ab") as stream:
        child = subprocess.Popen(  # noqa: S603 - argv is assembled by commands_for
            list(command),
            stdout=stream,
            stderr=subprocess.STDOUT,
            env=environment,
        )
    return int(child.pid)


def _process_gone(pid: int) -> bool:
    """Whether a process has exited, including one that is an unreaped zombie.

    ``kill(pid, 0)`` succeeds for a zombie, so a process we started would look
    alive until someone reaps it and the drain would always run to its deadline.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    try:
        reaped, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass
    else:
        return reaped == pid
    try:
        result = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return False
    state = result.stdout.strip()
    return not state or state.startswith("Z")


def terminate_process(pid: int, grace_seconds: float = DRAIN_SECONDS) -> str:
    """Ask one process to stop, wait for it to drain, then kill it.

    Returns ``"exited"`` when the process finished its own shutdown (uvicorn
    finishes in-flight requests, including orders), ``"killed"`` when the drain
    deadline expired and SIGKILL was needed, or ``"absent"`` when it was already
    gone.
    """
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "absent"
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        if _process_gone(pid):
            return "exited"
        time.sleep(0.05)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return "exited"
    return "killed"


class Supervisor:
    """Own the lifecycle of every component in the unit."""

    def __init__(
        self,
        config: GatewayConfig,
        *,
        launcher: Launcher = launch_process,
        terminator: Terminator = terminate_process,
    ) -> None:
        self.config = config
        self._launch = launcher
        self._terminate = terminator
        self._stop = threading.Event()

    @property
    def lock_path(self) -> Path:
        return self.config.lock_path

    def _read_lock_pid(self) -> int | None:
        try:
            raw = self.lock_path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if not raw.isdigit():
            return None
        return int(raw)

    def _acquire_lock(self) -> None:
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        existing = self._read_lock_pid()
        if existing is not None and existing != os.getpid() and process_alive(existing):
            raise RuntimeError(f"gateway already running (pid {existing})")
        try:
            self.lock_path.write_text(str(os.getpid()), encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"cannot write lock: {exc}") from exc

    def _release_lock(self) -> None:
        try:
            current = self._read_lock_pid()
            if current in {None, os.getpid()}:
                self.lock_path.unlink()
        except OSError:
            pass

    def _log_event(self, event: str, **fields: object) -> None:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "event": event,
            **fields,
        }
        try:
            with self.config.log_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(payload, sort_keys=True) + "\n")
        except OSError:
            pass

    def start(self) -> tuple[ComponentState, ...]:
        """Create the data directory, start process-backed components and record state."""
        validate_bind_security(self.config)
        self._acquire_lock()
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self.config.save()
        commands = commands_for(self.config)
        environment = child_environment(self.config)
        states: list[ComponentState] = []
        for name in COMPONENTS:
            if name in API_RESIDENT_COMPONENTS:
                states.append(ComponentState(name=name, status="in_api"))
                continue
            try:
                pid = self._launch(commands[name], self.config.log_path, environment)
            except OSError:
                states.append(
                    ComponentState(name=name, status="stopped", detail="component did not start")
                )
            else:
                states.append(ComponentState(name=name, status="running", pid=pid))
        resolved = tuple(states)
        write_states(self.config, resolved)
        if any(
            state.status in {"stopped", "unreadable"}
            for state in resolved
            if state.name in commands_for(self.config)
        ):
            # A partial start is not a running unit; release the lock so the operator can fix
            # the cause and retry without fighting a stale owner.
            self._release_lock()
        return resolved

    def stop_owner(self, *, timeout: float = STOP_WAIT_SECONDS) -> bool | None:
        """Ask the supervisor that owns this unit to drain and exit.

        The supervisor that ran ``start`` owns the lock and the foreground watch
        loop. Signalling it, instead of only terminating components from here,
        is what keeps the watcher from restarting them while it drains.

        Returns ``True`` when the owner exited, ``False`` when it was still
        alive at the deadline, and ``None`` when no live supervisor owned the
        unit (there was nothing to ask).
        """
        pid = self._read_lock_pid()
        if pid is None or pid == os.getpid() or _process_gone(pid):
            return None
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if _process_gone(pid):
                return True
            time.sleep(0.05)
        return False

    def stop(self) -> tuple[ComponentState, ...]:
        """Stop every process we started and publish the stopped snapshot.

        Components stop in the unit's documented order, so the API goes first:
        its SIGTERM is a graceful shutdown that finishes in-flight orders, and
        the executor and agent runtime are stopped only after it has exited or
        its drain deadline expired. A component that had to be killed is
        recorded as such instead of reading like a clean stop.
        """
        self._stop.set()
        current = read_states(self.config)
        by_name = {component.name: component for component in current}
        outcomes: dict[str, str] = {}
        for name in COMPONENTS:
            component = by_name.get(name)
            if component is None or component.status != "running" or component.pid is None:
                continue
            outcome = self._terminate(component.pid)
            outcomes[name] = outcome
            self._log_event("gateway.stop", component=name, outcome=outcome)
        stopped = tuple(
            ComponentState(
                name=component.name,
                status="stopped",
                detail=(
                    "drain deadline expired; killed"
                    if outcomes.get(component.name) == "killed"
                    else component.detail
                ),
            )
            for component in current
        )
        write_states(self.config, stopped)
        self._release_lock()
        return stopped

    def watch(self, *, poll_seconds: float = _POLL_SECONDS) -> int:
        """Monitor process-backed components and restart them if they exit.

        Returns 0 when stopped cleanly. This is a foreground loop; callers that need a
        one-shot start should use ``start()`` directly.
        """

        def _handle_stop(_signum: int, _frame: object) -> None:
            self._stop.set()

        old_term = signal.getsignal(signal.SIGTERM)
        old_int = signal.getsignal(signal.SIGINT)
        try:
            signal.signal(signal.SIGTERM, _handle_stop)
            signal.signal(signal.SIGINT, _handle_stop)
        except Exception:  # noqa: BLE001 - signal setup may fail in threads/tests
            pass
        try:
            while not self._stop.is_set():
                states = list(read_states(self.config))
                commands = commands_for(self.config)
                environment = child_environment(self.config)
                changed = False
                for i, component in enumerate(states):
                    if component.name not in commands:
                        continue
                    if component.status != "running" or component.pid is None:
                        continue
                    if process_alive(component.pid):
                        continue
                    self._log_event(
                        "component.restart", component=component.name, old_pid=component.pid
                    )
                    try:
                        pid = self._launch(
                            commands[component.name], self.config.log_path, environment
                        )
                    except OSError:
                        states[i] = ComponentState(
                            name=component.name, status="stopped", detail="restart failed"
                        )
                        self._log_event("component.restart_failed", component=component.name)
                    else:
                        states[i] = ComponentState(name=component.name, status="running", pid=pid)
                        self._log_event("component.restarted", component=component.name, pid=pid)
                    changed = True
                if changed:
                    write_states(self.config, states)
                self._stop.wait(poll_seconds)
        finally:
            try:
                signal.signal(signal.SIGTERM, old_term)
                signal.signal(signal.SIGINT, old_int)
            except Exception:  # noqa: BLE001
                pass
        self.stop()
        return 0
