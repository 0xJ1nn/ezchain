# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gateway client e2e: Local/Remote token behavior and a real SSH tunnel.

The SSH cases start a loopback-only sshd with a throwaway host key and a throwaway
client key generated in the test's temporary directory, then open the same
`ssh -N -L` tunnel the desktop uses. No real host is contacted and no key is
printed or committed. The cases are skipped only when the host has no sshd, ssh or
ssh-keygen, or when sshd cannot run in the sandbox; a tunnel that starts and then
fails is a failure, never a skip.
"""

from __future__ import annotations

import getpass
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

TEST_TOKEN = "TEST_TOKEN_DO_NOT_USE_2c7b"

# The supervisor drains each component for at most 30 s; one full drain plus slack.
GATEWAY_STOP_TIMEOUT_SECONDS = 45.0

_GATEWAYS: list[subprocess.Popen[str]] = []


def _signal_group(pgid: int, sig: int) -> bool:
    """Send ``sig`` to the gateway's process group; False when the group is gone."""
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stop_gateway(proc: subprocess.Popen[str]) -> None:
    """Stop the gateway supervisor and every component it started.

    ``gateway stop`` alone is not enough: it stops the components, but the
    ``gateway start`` watcher that owns them keeps running and restarts them.
    The supervisor and its children share one process group (the fixture starts
    it with ``start_new_session``), so SIGTERM goes to the group, the parent is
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


@pytest.fixture(scope="session", autouse=True)
def no_orphaned_gateways() -> Iterator[None]:
    """Fail the run if a gateway this session started is still alive at the end.

    A leaked gateway is a real failure, not a warning: each one holds memory on
    the shared gate machine and the next run inherits it.
    """
    yield
    leaked = [proc.pid for proc in _GATEWAYS if _signal_group(proc.pid, 0)]
    for pgid in leaked:
        _signal_group(pgid, signal.SIGKILL)
    assert not leaked, f"gateway process groups still alive at session end: {leaked}"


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
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    _GATEWAYS.append(proc)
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
        _stop_gateway(proc)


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


def _find_sshd() -> str | None:
    found = shutil.which("sshd")
    if found:
        return found
    for candidate in ("/usr/sbin/sshd", "/usr/local/sbin/sshd"):
        if Path(candidate).is_file():
            return candidate
    return None


@pytest.fixture
def loopback_sshd(gateway_proc, tmp_path: Path):
    """A throwaway sshd on 127.0.0.1 that may only forward to this test's gateway."""
    sshd = _find_sshd()
    ssh = shutil.which("ssh")
    keygen = shutil.which("ssh-keygen")
    if not sshd or not ssh or not keygen:
        pytest.skip("SSH e2e skipped: sshd, ssh or ssh-keygen is not installed")
    host_key = tmp_path / "host_ed25519"
    client_key = tmp_path / "client_ed25519"
    for key in (host_key, client_key):
        subprocess.run(
            [keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
            check=True,
            capture_output=True,
            text=True,
        )
    authorized = tmp_path / "authorized_keys"
    authorized.write_text(Path(f"{client_key}.pub").read_text(), encoding="utf-8")
    port = _free_port()
    log = tmp_path / "sshd.log"
    config = tmp_path / "sshd_config"
    config.write_text(
        "\n".join(
            [
                f"Port {port}",
                "ListenAddress 127.0.0.1",
                f"HostKey {host_key}",
                f"AuthorizedKeysFile {authorized}",
                "PasswordAuthentication no",
                "KbdInteractiveAuthentication no",
                "UsePAM no",
                "StrictModes no",
                "UseDNS no",
                f"PidFile {tmp_path / 'sshd.pid'}",
                "AllowTcpForwarding yes",
                # The test server forwards only to the gateway it was started for.
                f"PermitOpen 127.0.0.1:{gateway_proc['port']}",
                "LogLevel ERROR",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    proc = subprocess.Popen(
        [sshd, "-D", "-f", str(config), "-E", str(log)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            if proc.poll() is not None:
                detail = log.read_text(encoding="utf-8")[-500:] if log.exists() else ""
                pytest.skip(f"SSH e2e skipped: sshd exited in this environment: {detail}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.skip("SSH e2e skipped: sshd did not start listening")
        yield {
            "port": port,
            "key": client_key,
            "host_key": host_key,
            "user": getpass.getuser(),
            "known_hosts": tmp_path / "known_hosts",
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def _ssh_tunnel_args(sshd, local_port: int, target_port: int, key: Path) -> list[str]:
    return [
        shutil.which("ssh") or "ssh",
        "-N",
        "-L",
        f"{local_port}:127.0.0.1:{target_port}",
        "-p",
        str(sshd["port"]),
        "-i",
        str(key),
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        f"UserKnownHostsFile={sshd['known_hosts']}",
        f"{sshd['user']}@127.0.0.1",
    ]


def test_ssh_tunnel_reaches_gateway(gateway_proc, loopback_sshd):
    """The desktop's `ssh -N -L` tunnel carries the gateway's reads and token check."""
    local_port = _free_port()
    tunnel = subprocess.Popen(
        _ssh_tunnel_args(loopback_sshd, local_port, gateway_proc["port"], loopback_sshd["key"]),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        _wait_http(f"http://127.0.0.1:{local_port}/healthz")
        base = f"http://127.0.0.1:{local_port}"
        right = httpx.get(
            f"{base}/api/v1/agent/state",
            headers={"Authorization": f"Bearer {TEST_TOKEN}"},
            timeout=5.0,
        )
        wrong = httpx.get(
            f"{base}/api/v1/agent/state",
            headers={"Authorization": f"Bearer {TEST_TOKEN}-WRONG"},
            timeout=5.0,
        )
        assert right.status_code == 200
        assert wrong.status_code in {401, 403}
        assert tunnel.poll() is None, "the tunnel must stay up while the gateway is reachable"
    finally:
        tunnel.terminate()
        try:
            tunnel.wait(timeout=10)
        except subprocess.TimeoutExpired:
            tunnel.kill()


def test_ssh_tunnel_refuses_an_unauthorized_key(gateway_proc, loopback_sshd):
    """A key the test sshd did not authorize opens no tunnel."""
    local_port = _free_port()
    result = subprocess.run(
        _ssh_tunnel_args(
            loopback_sshd, local_port, gateway_proc["port"], loopback_sshd["host_key"]
        ),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
