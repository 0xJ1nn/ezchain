# SPDX-License-Identifier: AGPL-3.0-or-later
"""A live build refuses without its own signed gate record.

The record here is a test vector signed with an obviously invalid key. It never
enables live mode: the point is to prove the refusal, not to arm a venue.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest

from ezchain_api.config import Settings
from ezchain_api.mode import LiveGateRefused, build_fingerprint, derive_execution_mode
from ezchain_core import utcnow

BUILD = "bench-test-build"
OTHER_BUILD = "another-bench-test-build"
TEST_ONLY_KEY = "k" * 32


def settings(path: Path | None, build: str = BUILD) -> Settings:
    """Bypass boot validation so the derivation itself can be exercised."""
    return Settings(
        environment="test",
        build_hash=build,
        live_gate_record=None if path is None else str(path),
        live_gate_key=TEST_ONLY_KEY,
    ).model_copy(update={"execution_mode": "live"})


def sign(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hmac.new(TEST_ONLY_KEY.encode(), body, hashlib.sha256).hexdigest()


def record(path: Path, **overrides: Any) -> None:
    payload: dict[str, Any] = {
        "schema_version": 2,
        "build_hash": BUILD,
        "build_fingerprint": build_fingerprint(BUILD),
        "checklist_version": "2026-11-10",
        "approver": "owner",
        "approved_at": utcnow().isoformat(),
    }
    payload.update(overrides)
    path.write_text(json.dumps({**payload, "signature": sign(payload)}), encoding="utf-8")


def test_missing_gate_record_refuses(tmp_path: Path) -> None:
    with pytest.raises(LiveGateRefused, match="EZCHAIN_LIVE_GATE_RECORD"):
        derive_execution_mode(settings(None))


def test_gate_record_for_another_build_refuses(tmp_path: Path) -> None:
    path = tmp_path / "live-gate.json"
    record(path, build_hash=OTHER_BUILD)

    with pytest.raises(LiveGateRefused, match="is for build"):
        derive_execution_mode(settings(path))


def test_gate_record_with_another_signature_refuses(tmp_path: Path) -> None:
    path = tmp_path / "live-gate.json"
    payload = {
        "schema_version": 2,
        "build_hash": BUILD,
        "build_fingerprint": build_fingerprint(BUILD),
        "checklist_version": "2026-11-10",
        "approver": "owner",
        "approved_at": "2026-11-10T00:00:00+00:00",
        "signature": "0" * 64,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(LiveGateRefused, match="not signed by"):
        derive_execution_mode(settings(path))


def test_a_signed_record_for_this_build_still_refuses_an_unshipped_executor(tmp_path: Path) -> None:
    path = tmp_path / "live-gate.json"
    record(path)

    with pytest.raises(LiveGateRefused) as raised:
        derive_execution_mode(settings(path))
    assert "executor" in str(raised.value)
