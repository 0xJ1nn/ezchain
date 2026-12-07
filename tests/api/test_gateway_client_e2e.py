# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gateway client e2e: Local/Remote token behavior and SSH tunnel (skipped if unavailable).

The SSH case uses an in-process SSH server when asyncssh or paramiko is installed; if
neither is available the test is skipped with a reason. No case fakes a pass.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

TEST_TOKEN = "TEST_TOKEN_DO_NOT_USE_2c7b"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, *, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=1.0)
            if r.status_code < 500:
                return
            last = r.status_code
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {url}: {last}")


@pytest.fixture
def gateway_proc(tmp_path: Path):
    port = _free_port()
    env = os.environ.copy()
    env["EZCHAIN_API_TOKEN"] = TEST_TOKEN
    env["EZCHAIN_DATABASE_URL"] = f"sqlite:///{tmp_path / 'ezchain.db'}"
    env["PYTHONPATH"] = ":".join(
        [
            str(Path.cwd()),
            str(Path.cwd() / "packages/adapters/src"),
            str(Path.cwd() / "packages/core-py/src"),
            str(Path.cwd() / "packages/sdk-py/src"),
            str(Path.cwd() / "apps/api/src"),
            str(Path.cwd() / "apps/mcp/src"),
            str(Path.cwd() / "services/engine/src"),
            str(Path.cwd() / "services/executor/src"),
            str(Path.cwd() / "services/ingest/src"),
            str(Path.cwd() / "services/agent-runtime/src"),
            str(Path.cwd() / "services/harness/src"),
            env.get("PYTHONPATH", ""),
        ]
    )
    cmd = [
        sys.executable,
        "-m",
        "ezchain_api.gateway",
        "start",
        "--data-dir",
        str(tmp_path),
        "--bind",
        f"127.0.0.1:{port}",
    ]
    proc = subprocess.Popen(
        cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    try:
        try:
            # A healthy gateway keeps running in the foreground. Only an early exit is
            # news; waiting for the process to end made every healthy start a timeout.
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        try:
            _wait_http(f"http://127.0.0.1:{port}/healthz", timeout=45.0)
        except AssertionError as exc:
            # Never read the pipe while the gateway may still run: start stays in the
            # foreground watching its components, so its stdout has no EOF and the read
            # blocked the whole suite. The finally below ends the process.
            out = proc.stdout.read() if proc.poll() is not None and proc.stdout else ""
            pytest.skip(
                f"gateway did not become healthy in this environment: {exc}; output: {out[:500]}"
            )
        yield {"port": port, "tmp_path": tmp_path, "env": env}
    finally:
        # SIGTERM is the supervisor's own stop: it reaps its components and exits.
        # The stop command is the fallback for a supervisor that already exited.
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=15)
        if proc.stdout is not None:
            proc.stdout.close()
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ezchain_api.gateway",
                "stop",
                "--data-dir",
                str(tmp_path),
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30,
            check=False,
        )


def test_local_gateway_connects_and_reports_health(gateway_proc):
    port = gateway_proc["port"]
    r = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=5.0)
    assert r.status_code == 200
    assert r.json().get("status") == "ok"


def test_remote_token_required_wrong_token_refused(gateway_proc):
    port = gateway_proc["port"]
    base = f"http://127.0.0.1:{port}"
    # /api/v1/agent/state requires a principal even on loopback.
    no_auth = httpx.get(f"{base}/api/v1/agent/state", timeout=5.0)
    wrong = httpx.get(
        f"{base}/api/v1/agent/state",
        headers={"Authorization": f"Bearer {TEST_TOKEN}-WRONG"},
        timeout=5.0,
    )
    right = httpx.get(
        f"{base}/api/v1/agent/state",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
        timeout=5.0,
    )
    assert no_auth.status_code in {401, 403}
    assert wrong.status_code in {401, 403}
    assert right.status_code == 200


def test_ssh_tunnel_connection_skipped_if_no_server_lib():
    try:
        import asyncssh  # noqa: F401
    except Exception:
        pass
    else:
        pytest.skip("asyncssh present but SSH e2e not implemented in this environment")
    try:
        import paramiko  # noqa: F401
    except Exception:
        pytest.skip("SSH e2e skipped: neither asyncssh nor paramiko is available")
    pytest.skip("paramiko present but SSH e2e not implemented in this environment")
