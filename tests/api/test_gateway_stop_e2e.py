# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gateway stop e2e: stop stops the supervisor, not only the components.

``gateway start`` runs a supervisor that owns the components and restarts any
that exit. ``gateway stop`` therefore has to stop that supervisor too: stopping
only the components leaves the watcher alive to relaunch them. The gateway runs
in its own session and the fixture tears the whole process group down, so a
failed assertion cannot leak a gateway tree into the next test.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

TEST_TOKEN = "TEST_TOKEN_DO_NOT_USE_2c7b"

# The supervisor drains each component for at most 30 s; one full drain plus slack.
GATEWAY_STOP_TIMEOUT_SECONDS = 45.0
# A surviving watcher polls every 0.5 s, so a restart would show up well inside this.
NO_RESTART_SECONDS = 3.0


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, *, timeout: float = 45.0) -> None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=1.0)
            if response.status_code < 500:
                return
            last = response.status_code
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {url}: {last}")


def _process_gone(pid: int) -> bool:
    """Whether a process has exited, including one that is an unreaped zombie."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    result = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)],
        capture_output=True,
        text=True,
        check=False,
    )
    state = result.stdout.strip()
    return not state or state.startswith("Z")


def _signal_group(pgid: int, sig: int) -> bool:
    """Send ``sig`` to the gateway's process group; False when the group is gone."""
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stop_gateway(proc: subprocess.Popen[str]) -> None:
    """Stop the gateway supervisor and every component it started.

    The supervisor and its children share one process group (the fixture starts
    them with ``start_new_session``), so SIGTERM goes to the group, the parent is
    waited for, and anything still alive after the drain deadline is killed.
    """
    _signal_group(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=GATEWAY_STOP_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    # The parent may have exited while a component it launched is still alive.
    if _signal_group(proc.pid, 0):
        _signal_group(proc.pid, signal.SIGKILL)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    if proc.stdout is not None:
        proc.stdout.close()


def _gateway_environment(tmp_path: Path) -> dict[str, str]:
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["EZCHAIN_API_TOKEN"] = TEST_TOKEN
    env["EZCHAIN_DATABASE_URL"] = f"sqlite:///{tmp_path / 'ezchain.db'}"
    env["PYTHONPATH"] = ":".join(
        [
            str(root),
            str(root / "packages/adapters/src"),
            str(root / "packages/core-py/src"),
            str(root / "packages/sdk-py/src"),
            str(root / "apps/api/src"),
            str(root / "apps/mcp/src"),
            str(root / "services/engine/src"),
            str(root / "services/executor/src"),
            str(root / "services/ingest/src"),
            str(root / "services/agent-runtime/src"),
            str(root / "services/harness/src"),
            env.get("PYTHONPATH", ""),
        ]
    )
    return env


@pytest.fixture
def gateway_proc(tmp_path: Path) -> Iterator[dict[str, Any]]:
    port = _free_port()
    env = _gateway_environment(tmp_path)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "ezchain_api.gateway",
            "start",
            "--data-dir",
            str(tmp_path),
            "--bind",
            f"127.0.0.1:{port}",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        else:
            output = proc.stdout.read() if proc.stdout else ""
            pytest.fail(f"gateway exited before it was healthy: {output[:1000]}")
        try:
            _wait_http(f"http://127.0.0.1:{port}/healthz", timeout=45.0)
        except AssertionError as exc:
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                pytest.fail(f"gateway exited before it was healthy: {exc}; output: {output[:1000]}")
            pytest.skip(f"gateway did not become healthy in this environment: {exc}")
        yield {"proc": proc, "port": port, "tmp_path": tmp_path, "env": env}
    finally:
        _stop_gateway(proc)


def test_gateway_stop_stops_the_supervisor_and_every_component(
    gateway_proc: dict[str, Any],
) -> None:
    proc: subprocess.Popen[str] = gateway_proc["proc"]
    tmp_path: Path = gateway_proc["tmp_path"]
    state_path = tmp_path / "gateway.state.json"

    before = json.loads(state_path.read_text(encoding="utf-8"))
    running = {
        row["name"]: row["pid"]
        for row in before["components"]
        if row.get("status") == "running" and row.get("pid")
    }
    assert set(running) == {"api", "executor", "agent-runtime"}

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ezchain_api.gateway",
            "stop",
            "--data-dir",
            str(tmp_path),
        ],
        env=gateway_proc["env"],
        capture_output=True,
        text=True,
        timeout=GATEWAY_STOP_TIMEOUT_SECONDS + 60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    # The supervisor must exit too: a surviving watcher restarts what was stopped.
    assert proc.wait(timeout=GATEWAY_STOP_TIMEOUT_SECONDS) == 0
    for name, pid in running.items():
        assert _process_gone(pid), f"{name} ({pid}) is still running after gateway stop"

    # Nothing restarts during the window a surviving watcher would have used.
    time.sleep(NO_RESTART_SECONDS)
    after = json.loads(state_path.read_text(encoding="utf-8"))
    assert {row["status"] for row in after["components"]} == {"stopped"}
    for name, pid in running.items():
        assert _process_gone(pid), f"{name} was restarted after gateway stop"
    assert not (tmp_path / "gateway.lock").exists()
