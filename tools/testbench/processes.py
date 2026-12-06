# SPDX-License-Identifier: AGPL-3.0-or-later
"""Process supervision shared by Anvil and the Solana validator."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

STATE_DIR = Path.home() / ".cache" / "ezchain-testbench"


@dataclass(frozen=True)
class ProcessHandle:
    """A started local node and the files that let us stop it later."""

    name: str
    pid: int
    log: Path
    pidfile: Path


class ToolMissing(RuntimeError):
    """A bench tool is not installed by Homebrew on this host."""


def require_tool(name: str) -> str:
    """Return the path to a Homebrew-installed tool or explain that it is absent."""
    path = shutil.which(name)
    if path is None:
        raise ToolMissing(f"{name} is not installed; install it with: brew install {name}")
    return path


def state_dir() -> Path:
    """Create the private state directory; it holds logs and pids, never keys."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR


def rpc(url: str, method: str, params: list[object], timeout: float = 3.0) -> object:
    """Call a local JSON-RPC endpoint and return its result."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    if "error" in payload:
        raise RuntimeError(f"{method}: {payload['error']}")
    return payload["result"]


def wait_for(method_url: str, method: str, params: list[object], timeout: float = 60.0) -> None:
    """Wait for a node to answer a readiness method, or raise with its last error."""
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            rpc(method_url, method, params)
            return
        except (OSError, urllib.error.URLError, RuntimeError, TimeoutError) as exc:
            last = exc
            time.sleep(0.25)
    raise RuntimeError(f"{method_url} did not become ready: {last}")


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    """Say whether a local port is already accepting connections."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((host, port)) == 0


def start(name: str, command: list[str]) -> ProcessHandle:
    """Start a node detached, recording stdout and stderr in the state directory."""
    directory = state_dir()
    log = directory / f"{name}.log"
    handle = ProcessHandle(name, 0, log, directory / f"{name}.pid")
    if handle.pidfile.exists():
        old = int(handle.pidfile.read_text().strip())
        if _alive(old):
            raise RuntimeError(f"{name} is already running as pid {old}")
        handle.pidfile.unlink()
    with log.open("wb") as sink:
        child = subprocess.Popen(
            command, stdout=sink, stderr=subprocess.STDOUT, start_new_session=True
        )
    handle = ProcessHandle(name, child.pid, log, handle.pidfile)
    handle.pidfile.write_text(str(child.pid))
    return handle


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop(handle: ProcessHandle) -> bool:
    """Stop a recorded node, returning whether it was running."""
    if not handle.pidfile.exists():
        return False
    pid = int(handle.pidfile.read_text().strip())
    was_alive = _alive(pid)
    if was_alive:
        os.kill(pid, signal.SIGTERM)
        # Anvil and the validator release their ports a moment after SIGTERM. A fresh
        # `up` in the same command must not race that teardown.
        for _ in range(50):
            if not _alive(pid):
                break
            time.sleep(0.1)
    handle.pidfile.unlink()
    return was_alive
