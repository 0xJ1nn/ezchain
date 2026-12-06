# SPDX-License-Identifier: AGPL-3.0-or-later
"""The compromised-key drill must not rewrite the committed evidence during tests."""

from __future__ import annotations

from pathlib import Path

from tools.ops.compromised_key_drill import main

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence" / "compromised-key-drill-2026-12-02.md"


def test_drill_writes_only_the_requested_path(tmp_path: Path) -> None:
    before = EVIDENCE.read_bytes()

    output = tmp_path / "transcript.md"
    exit_code = main(["--output", str(output)])

    assert exit_code == 0
    assert output.is_file()
    transcript = output.read_text(encoding="utf-8")
    assert "Time to kill:" in transcript
    assert "under the 60 s bound" in transcript
    assert EVIDENCE.read_bytes() == before
