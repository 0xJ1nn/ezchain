"""Gateway service commands and service-file generators.

These tests cover the service lifecycle commands added for the gateway field. They do
not load launchd, systemd or schtasks on the test host; generator output and command
wiring are tested directly.
"""

from __future__ import annotations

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


def test_supervisor_refuses_second_start_when_lock_is_alive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ezchain_api.gateway import supervisor as gateway_supervisor

    config = config_at(tmp_path)
    config.lock_path.write_text("424242", encoding="utf-8")
    monkeypatch.setattr(gateway_supervisor, "process_alive", lambda pid: pid == 424242)

    sup = gateway_supervisor.Supervisor(
        config, launcher=lambda c, p, e: 900, terminator=lambda pid: None
    )
    with pytest.raises(RuntimeError, match="already running"):
        sup.start()
