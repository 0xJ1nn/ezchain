# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gateway service commands and service-file generators.

These tests cover the service lifecycle commands added for the gateway field. They do
not load launchd, systemd or schtasks on the test host; generator output and command
wiring are tested directly.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from ezchain_api.gateway import cli as gateway_cli
from ezchain_api.gateway import config as gateway_config
from ezchain_api.gateway import services as gateway_services

TEST_TOKEN = "TEST_TOKEN_DO_NOT_USE_2c7b"


def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        gateway_config.TOKEN_ENV,
        gateway_config.TLS_CERT_ENV,
        gateway_config.TLS_KEY_ENV,
        gateway_config.CONFIG_ENV,
        gateway_config.DATA_DIR_ENV,
    ):
        monkeypatch.delenv(name, raising=False)


def config_at(tmp_path: Path, **overrides: object) -> gateway_config.GatewayConfig:
    return gateway_config.GatewayConfig(data_dir=tmp_path, **overrides)  # type: ignore[arg-type]


def test_logs_command_prints_existing_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = config_at(tmp_path)
    config.log_path.write_text("line1\nline2\nline3\n", encoding="utf-8")

    code = gateway_cli.run_logs(config, lines=2)
    out = capsys.readouterr().out

    assert code == 0
    assert "line1" not in out
    assert "line2" in out
    assert "line3" in out


def test_logs_command_missing_file_is_not_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = gateway_cli.run_logs(config_at(tmp_path))
    out = capsys.readouterr().out
    assert code == 0
    assert "no log file" in out


def test_token_command_prints_configured_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    clean_environment(monkeypatch)
    monkeypatch.setenv(gateway_config.TOKEN_ENV, TEST_TOKEN)
    config = gateway_config.load_config(data_dir=tmp_path, validate_security=False)

    code = gateway_cli.run_token(config)
    out = capsys.readouterr().out.strip()

    assert code == 0
    assert out == TEST_TOKEN


def test_token_command_fails_when_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    clean_environment(monkeypatch)
    config = gateway_config.load_config(data_dir=tmp_path)

    code = gateway_cli.run_token(config)
    out = capsys.readouterr().out

    assert code == 1
    assert "no token" in out


def test_launchd_plist_contains_label_and_command(tmp_path: Path) -> None:
    config = config_at(tmp_path, bind="127.0.0.1:9999", mode="paper")
    plist = gateway_services.launchd_plist(config)

    assert gateway_services.SERVICE_LABEL in plist
    assert "RunAtLoad" in plist
    assert "KeepAlive" in plist
    assert str(config.data_dir) in plist
    assert "--bind" in plist
    assert "127.0.0.1:9999" in plist
    assert TEST_TOKEN not in plist


def test_service_definitions_restart_only_after_a_crash(tmp_path: Path) -> None:
    """A clean exit from `gateway stop` must not be a reason to start again."""
    config = config_at(tmp_path)
    plist = gateway_services.launchd_plist(config)
    assert "<key>SuccessfulExit</key>" in plist
    assert "<key>KeepAlive</key>\n  <true/>" not in plist

    unit = gateway_services.systemd_unit(config)
    assert "Restart=on-failure" in unit
    assert "Restart=always" not in unit

    task = gateway_services.windows_task_xml(config)
    assert "RestartOnFailure" not in task


def test_systemd_user_unit_contains_execstart_and_wanted_by(tmp_path: Path) -> None:
    config = config_at(tmp_path)
    unit = gateway_services.systemd_unit(config, system=False)

    assert "[Service]" in unit
    assert "ExecStart=" in unit
    assert "WantedBy=default.target" in unit
    assert "Restart=on-failure" in unit
    assert str(config.data_dir) in unit


def test_systemd_system_unit_uses_multi_user_target(tmp_path: Path) -> None:
    unit = gateway_services.systemd_unit(config_at(tmp_path), system=True)
    assert "WantedBy=multi-user.target" in unit


def test_windows_task_xml_contains_command_and_logon_trigger(tmp_path: Path) -> None:
    config = config_at(tmp_path, mode="paper")
    xml = gateway_services.windows_task_xml(config)

    assert "<LogonTrigger>" in xml
    assert gateway_services.SERVICE_NAME in xml or "ezchain" in xml
    assert "ExecStart" not in xml  # systemd term should not appear
    assert "<Command>" in xml
    assert str(config.data_dir) in xml


def test_install_service_writes_file_without_activation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = config_at(tmp_path)
    monkeypatch.setattr(
        gateway_services, "launchd_path", lambda: tmp_path / "io.ezchain.gateway.plist"
    )

    code, message, path = gateway_services.install_service(
        config, platform="darwin", activate=False
    )

    assert code == 0
    assert path.exists()
    assert gateway_services.SERVICE_LABEL in path.read_text(encoding="utf-8")
    assert "installed" in message


def test_uninstall_service_removes_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = config_at(tmp_path)
    target = tmp_path / "io.ezchain.gateway.plist"
    target.write_text("test", encoding="utf-8")
    monkeypatch.setattr(gateway_services, "launchd_path", lambda: target)
    monkeypatch.setattr(gateway_services, "_run", lambda cmd: (0, ""))

    code, message, path = gateway_services.uninstall_service(config, platform="darwin")

    assert code == 0
    assert not target.exists()
    assert "uninstalled" in message


def test_install_service_unknown_platform(tmp_path: Path) -> None:
    code, message, _ = gateway_services.install_service(
        config_at(tmp_path), platform="plan9", activate=False
    )
    assert code == 1
    assert "unsupported" in message


def test_gateway_command_includes_tls_and_mode(tmp_path: Path) -> None:
    cert = tmp_path / "c.pem"
    key = tmp_path / "k.pem"
    config = config_at(
        tmp_path, bind="0.0.0.0:8443", tls=True, tls_cert=cert, tls_key=key, mode="paper"
    )
    cmd = gateway_services.gateway_command(config)

    assert "--tls" in cmd
    assert "--tls-cert" in cmd
    assert str(cert) in cmd
    assert "--bind" in cmd
    assert "0.0.0.0:8443" in cmd


def test_supervisor_refuses_second_start_while_lock_is_held(tmp_path: Path) -> None:
    from ezchain_api.gateway import supervisor as gateway_supervisor

    config = config_at(tmp_path)
    first = gateway_supervisor.Supervisor(
        config, launcher=lambda c, p, e: 900, terminator=lambda pid: "exited"
    )
    second = gateway_supervisor.Supervisor(
        config, launcher=lambda c, p, e: 901, terminator=lambda pid: "exited"
    )
    first.start()
    try:
        with pytest.raises(RuntimeError, match="already running"):
            second.start()
    finally:
        first.stop()


def _public(tmp_path: Path, **overrides: object) -> gateway_config.GatewayConfig:
    cert = tmp_path / "c.pem"
    key = tmp_path / "k.pem"
    values: dict[str, object] = {
        "bind": "0.0.0.0:8443",
        "tls": True,
        "tls_cert": cert,
        "tls_key": key,
        "token": TEST_TOKEN,
    }
    values.update(overrides)
    return config_at(tmp_path, **values)


def test_install_service_writes_the_token_to_an_owner_only_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _public(tmp_path)
    monkeypatch.setattr(
        gateway_services, "launchd_path", lambda: tmp_path / "io.ezchain.gateway.plist"
    )

    code, message, path = gateway_services.install_service(
        config, platform="darwin", activate=False
    )

    assert code == 0
    document = json.loads((tmp_path / "gateway.json").read_text(encoding="utf-8"))
    assert document["api_token"] == TEST_TOKEN
    assert stat.S_IMODE((tmp_path / "gateway.json").stat().st_mode) == 0o600
    # The service manager's own files and command line never carry the token.
    for generated in (
        path.read_text(encoding="utf-8"),
        gateway_services.launchd_plist(config),
        gateway_services.systemd_unit(config),
        gateway_services.windows_task_xml(config),
    ):
        assert TEST_TOKEN not in generated


def test_a_non_loopback_unit_runs_the_api_as_prod(tmp_path: Path) -> None:
    public = _public(tmp_path)
    assert "Environment=EZCHAIN_ENVIRONMENT=prod" in gateway_services.systemd_unit(public)
    plist = gateway_services.launchd_plist(public)
    assert "<key>EZCHAIN_ENVIRONMENT</key>" in plist and "<string>prod</string>" in plist
    loopback = config_at(tmp_path)
    assert "EZCHAIN_ENVIRONMENT" not in gateway_services.systemd_unit(loopback)
    assert "EZCHAIN_ENVIRONMENT" not in gateway_services.launchd_plist(loopback)


def test_install_refuses_a_non_loopback_bind_without_a_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _public(tmp_path, token=None)
    code, message, _ = gateway_services.install_service(config, platform="plan9", activate=False)
    assert code == 1 and "token" in message

    assert gateway_cli.run_install_service(config, platform="darwin") == 2
    assert "refused to install" in capsys.readouterr().out


def test_start_refuses_a_tokenless_public_bind_whatever_environment_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean_environment(monkeypatch)
    monkeypatch.setenv("EZCHAIN_ENVIRONMENT", "dev")
    with pytest.raises(gateway_config.GatewayConfigError) as raised:
        gateway_config.load_config(
            data_dir=tmp_path,
            bind="0.0.0.0:8443",
            tls=True,
            tls_cert=tmp_path / "c.pem",
            tls_key=tmp_path / "k.pem",
            validate_security=True,
        )
    assert "EZCHAIN_API_TOKEN" in str(raised.value)


def test_child_environment_forces_prod_off_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ezchain_api.gateway import supervisor as gateway_supervisor

    clean_environment(monkeypatch)
    monkeypatch.delenv("EZCHAIN_ENVIRONMENT", raising=False)
    environment = gateway_supervisor.child_environment(_public(tmp_path))
    assert environment["EZCHAIN_ENVIRONMENT"] == "prod"
    assert environment[gateway_config.TOKEN_ENV] == TEST_TOKEN

    loopback = gateway_supervisor.child_environment(config_at(tmp_path, token=TEST_TOKEN))
    assert "EZCHAIN_ENVIRONMENT" not in loopback


def test_the_shell_installer_merges_a_new_token_into_an_existing_document(
    tmp_path: Path,
) -> None:
    script = Path(__file__).resolve().parents[2] / "tools" / "install" / "gateway-install.sh"
    config = tmp_path / "gateway.json"
    config.write_text(json.dumps({"api_token": "OLD_TOKEN", "bind": "127.0.0.1:8080"}))

    result = subprocess.run(
        ["bash", str(script), "--data-dir", str(tmp_path)],
        env={**os.environ, "EZCHAIN_API_TOKEN": TEST_TOKEN},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    document = json.loads(config.read_text())
    assert document["api_token"] == TEST_TOKEN
    assert document["bind"] == "127.0.0.1:8080"
    assert stat.S_IMODE(config.stat().st_mode) & 0o077 == 0
    assert "token: stored" in result.stdout
