# SPDX-License-Identifier: AGPL-3.0-or-later
"""tools/ci.sh waits in a local job queue when one is installed, and only once."""

import os
import shutil
import subprocess
from pathlib import Path

CI = Path(__file__).resolve().parents[2] / "tools" / "ci.sh"


def _sandbox(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A copy of ci.sh in an empty tree, so the gate itself fails fast if it ever starts."""
    (tmp_path / "tools").mkdir()
    script = tmp_path / "tools" / "ci.sh"
    shutil.copy(CI, script)
    marker = tmp_path / "queued"
    queue = tmp_path / "fake-queue"
    queue.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {marker}\nexit 0\n')
    queue.chmod(0o755)
    return script, marker, queue


def _run(script: Path, **env: str) -> subprocess.CompletedProcess:
    base = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/tmp")}
    return subprocess.run(
        ["bash", str(script)],
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_an_installed_queue_runs_the_gate_through_it(tmp_path):
    script, marker, queue = _sandbox(tmp_path)
    result = _run(script, EZCHAIN_HEAVY_QUEUE=str(queue))
    assert result.returncode == 0
    args = marker.read_text().split("\n")
    assert args[0] == "run"
    assert args[1] == "--name"
    assert args[2].startswith("gate ")
    assert args[3:6] == ["--", "bash", str(script)]


def test_the_inner_run_does_not_queue_again(tmp_path):
    script, marker, queue = _sandbox(tmp_path)
    _run(script, EZCHAIN_HEAVY_QUEUE=str(queue), EZCHAIN_IN_HEAVY_QUEUE="1")
    assert not marker.exists()


def test_without_a_queue_the_gate_runs_as_before(tmp_path):
    script, marker, _ = _sandbox(tmp_path)
    _run(script)
    assert not marker.exists()
