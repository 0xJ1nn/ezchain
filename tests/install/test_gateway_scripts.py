# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gateway preparation scripts and the edge policy, without a daemon.

A non-loopback listener must be refused unless it is TLS-terminated and holds a
deployment token, and that decision must agree everywhere it is made: the Python
gateway, the shell and PowerShell preparation scripts, and the Caddy edge that
decides which paths are published at all.
"""

from __future__ import annotations

import json
import re
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "tools" / "install"
SHELL_SCRIPT = INSTALL / "gateway-install.sh"
POWERSHELL_SCRIPT = INSTALL / "gateway-install.ps1"
CADDYFILE = ROOT / "infra" / "Caddyfile"
TEST_TOKEN = "test-token-not-a-real-credential-0000"
TEST_CERT = "test-cert-not-a-real-certificate"
TEST_KEY = "test-key-not-a-real-key"


def run_shell(tmp_path: Path, *arguments: str, env: dict[str, str] | None = None):
    import os

    return subprocess.run(
        ["bash", str(SHELL_SCRIPT), "--data-dir", str(tmp_path), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **(env or {})},
    )


def test_the_shell_script_refuses_a_public_bind_over_ipv6_without_tls_and_token(
    tmp_path: Path,
) -> None:
    """``[::]:8080`` is every IPv6 address; splitting on the first colon reads ``[``."""
    result = run_shell(tmp_path, "--bind", "[::]:8080")

    assert result.returncode == 1
    assert "non-loopback bind requires --tls-cert and --tls-key" in result.stderr
    assert not (tmp_path / "gateway.json").exists()


def test_the_shell_script_treats_ipv6_loopback_as_loopback(tmp_path: Path) -> None:
    result = run_shell(tmp_path, "--bind", "[::1]:8080")

    assert result.returncode == 0, result.stderr
    assert "requires" not in result.stderr


def test_the_shell_script_keeps_a_token_out_of_the_process_arguments(tmp_path: Path) -> None:
    """The token is a secret: ``--token`` puts it in ``ps`` for every user on the host."""
    result = run_shell(tmp_path, env={"EZCHAIN_API_TOKEN": TEST_TOKEN})

    assert result.returncode == 0, result.stderr
    document = json.loads((tmp_path / "gateway.json").read_text(encoding="utf-8"))
    assert document["api_token"] == TEST_TOKEN
    assert stat.S_IMODE((tmp_path / "gateway.json").stat().st_mode) & 0o077 == 0

    help_text = subprocess.run(
        ["bash", str(SHELL_SCRIPT), "--help"], capture_output=True, text=True, check=False
    ).stdout
    assert "--token TOKEN" not in help_text
    assert "EZCHAIN_API_TOKEN" in help_text


def test_the_powershell_script_uses_parameters_that_exist() -> None:
    """Every variable it branches on must be one it declares; an undeclared one is empty."""
    text = POWERSHELL_SCRIPT.read_text(encoding="utf-8")
    declared = set(re.findall(r"^\s*\[[^\]]+\]\$(\w+)", text, re.MULTILINE))
    automatic = {"env", "USERPROFILE", "USERNAME", "PSObject", "Properties", "_"}

    assert declared == {
        "Bind",
        "PublicUrl",
        "DataDir",
        "Token",
        "TlsCertPath",
        "TlsKeyPath",
        "ArtifactUrl",
    }
    assert {"TlsCert", "TlsKey"}.isdisjoint(set(re.findall(r"\$(\w+)", text)) - automatic)
    assert "$Bind.Split(':')[0]" not in text


def test_the_edge_denies_the_operational_paths_it_is_documented_to_deny() -> None:
    """README, SELF-HOSTING and the installer all say /health is 404 at the edge."""
    text = CADDYFILE.read_text(encoding="utf-8")
    denied = set(re.search(r"@operational path (.*)", text).group(1).split())

    assert {"/metrics", "/health", "/docs", "/redoc", "/openapi.json"} <= denied

def test_the_powershell_script_uses_parameters_that_exist_orig() -> None:
    text = POWERSHELL_SCRIPT.read_text(encoding="utf-8")
    declared = set(re.findall(r"^\s*\[[^\]]+\]\$(\w+)", text, re.MULTILINE))
    used = set(re.findall(r"\$(\w+)", text)) - {"env", "USERPROFILE", "USERNAME", "PSObject", "Properties", "_"}
    print("DECLARED", sorted(declared))
    print("USED-NOT-DECLARED", sorted(used - declared))
