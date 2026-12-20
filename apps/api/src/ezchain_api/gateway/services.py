# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generate and install OS service definitions for the ezCHAIN gateway.

The generators produce deterministic files for launchd, systemd and Windows Task
Scheduler. They never embed deployment tokens or private keys: the token is written to
the config document with mode ``0600`` and the unit reads that document at startup, so
the service manager's own environment can stay empty. A non-loopback unit also carries
``EZCHAIN_ENVIRONMENT=prod`` so the API's tokenless development fallback cannot apply.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ezchain_core.filelock import owner_only

from .config import GatewayConfig, is_loopback_bind

SERVICE_LABEL = "io.ezchain.gateway"
SERVICE_NAME = "ezchain-gateway"


def gateway_command(config: GatewayConfig) -> list[str]:
    """The command that starts the gateway with the resolved config."""
    executable = shutil.which("ezchain-gateway") or "ezchain-gateway"
    command = [executable, "start", "--data-dir", str(config.data_dir)]
    if config.bind and config.bind != "127.0.0.1:8080":
        command += ["--bind", config.bind]
    if config.tls:
        command.append("--tls")
        if config.tls_cert:
            command += ["--tls-cert", str(config.tls_cert)]
        if config.tls_key:
            command += ["--tls-key", str(config.tls_key)]
    if config.mode and config.mode != "paper":
        command += ["--mode", config.mode]
    return command


def _escape_xml(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _escape_systemd(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def launchd_plist(config: GatewayConfig) -> str:
    args = gateway_command(config)
    args_xml = "\n".join(f"    <string>{_escape_xml(arg)}</string>" for arg in args)
    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
            '<plist version="1.0">',
            "<dict>",
            "  <key>Label</key>",
            f"  <string>{SERVICE_LABEL}</string>",
            "  <key>ProgramArguments</key>",
            "  <array>",
            args_xml,
            "  </array>",
            "  <key>RunAtLoad</key>",
            "  <true/>",
            # Restart only after a crash. Unconditional KeepAlive would bring the
            # unit back after `gateway stop`, which is not a stopped gateway.
            "  <key>KeepAlive</key>",
            "  <dict>",
            "    <key>SuccessfulExit</key>",
            "    <false/>",
            "  </dict>",
            "  <key>ThrottleInterval</key>",
            "  <integer>10</integer>",
            "  <key>StandardOutPath</key>",
            f"  <string>{_escape_xml(str(config.log_path))}</string>",
            "  <key>StandardErrorPath</key>",
            f"  <string>{_escape_xml(str(config.log_path))}</string>",
            *(
                [
                    "  <key>EnvironmentVariables</key>",
                    "  <dict>",
                    "    <key>EZCHAIN_ENVIRONMENT</key>",
                    "    <string>prod</string>",
                    "  </dict>",
                ]
                if not is_loopback_bind(config.bind)
                else []
            ),
            "</dict>",
            "</plist>",
            "",
        ]
    )


def systemd_unit(config: GatewayConfig, *, system: bool = False) -> str:
    args = " ".join(_escape_systemd(arg) for arg in gateway_command(config))
    env_lines = [f"Environment=EZCHAIN_GATEWAY_DATA_DIR={_escape_systemd(str(config.data_dir))}"]
    if not is_loopback_bind(config.bind):
        env_lines.append("Environment=EZCHAIN_ENVIRONMENT=prod")
    wanted_by = "multi-user.target" if system else "default.target"
    return "\n".join(
        [
            "[Unit]",
            "Description=ezCHAIN gateway (paper workstation supervisor)",
            "After=network.target",
            "",
            "[Service]",
            "Type=simple",
            f"ExecStart={args}",
            "Restart=on-failure",
            "RestartSec=5",
            *env_lines,
            f"StandardOutput=append:{config.log_path}",
            f"StandardError=append:{config.log_path}",
            "",
            "[Install]",
            f"WantedBy={wanted_by}",
            "",
        ]
    )


def windows_task_xml(config: GatewayConfig) -> str:
    command = gateway_command(config)
    exe = command[0]
    full_args = " ".join(command[1:])
    return "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-16"?>',
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">',
            "  <RegistrationInfo>",
            f"    <Description>ezCHAIN gateway ({_escape_xml(config.mode)})</Description>",
            "  </RegistrationInfo>",
            "  <Triggers>",
            "    <LogonTrigger><Enabled>true</Enabled></LogonTrigger>",
            "  </Triggers>",
            "  <Principals>",
            '    <Principal id="Author">',
            "      <LogonType>InteractiveToken</LogonType>",
            "      <RunLevel>LeastPrivilege</RunLevel>",
            "    </Principal>",
            "  </Principals>",
            "  <Settings>",
            "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>",
            "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>",
            "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>",
            "    <AllowHardTerminate>true</AllowHardTerminate>",
            "    <StartWhenAvailable>true</StartWhenAvailable>",
            "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>",
            "    <AllowStartOnDemand>true</AllowStartOnDemand>",
            "    <Enabled>true</Enabled>",
            "    <Hidden>false</Hidden>",
            "    <RunOnlyIfIdle>false</RunOnlyIfIdle>",
            "    <WakeToRun>false</WakeToRun>",
            "    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>",
            "    <Priority>7</Priority>",
            "  </Settings>",
            '  <Actions Context="Author">',
            "    <Exec>",
            f"      <Command>{_escape_xml(exe)}</Command>",
            f"      <Arguments>{_escape_xml(full_args)}</Arguments>",
            "    </Exec>",
            "  </Actions>",
            "</Task>",
            "",
        ]
    )


def _home() -> Path:
    return Path(os.environ.get("HOME") or str(Path.home())).expanduser()


def launchd_path() -> Path:
    return _home() / "Library" / "LaunchAgents" / f"{SERVICE_LABEL}.plist"


def systemd_user_path() -> Path:
    return _home() / ".config" / "systemd" / "user" / f"{SERVICE_NAME}.service"


def systemd_system_path() -> Path:
    return Path("/etc/systemd/system") / f"{SERVICE_NAME}.service"


def windows_task_path() -> Path:
    return _home() / f"{SERVICE_NAME}.task.xml"


def _run(command: list[str]) -> tuple[int, str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        output = (result.stdout or "") + (result.stderr or "")
        return result.returncode, output.strip()
    except FileNotFoundError as exc:
        return 127, str(exc)


def write_token_document(config: GatewayConfig) -> Path | None:
    """Store the deployment token where the installed unit reads it, never in the unit.

    The document is the same one ``load_config`` reads, so a service manager that starts
    with an empty environment still finds the token the operator installed. Its mode is
    ``0600``; keys already in the document are preserved. Nothing is written without a
    token, and the value is never printed or put on a command line.
    """
    if not config.token:
        return None
    path = config.config_path
    path.parent.mkdir(parents=True, exist_ok=True)
    document: dict[str, object] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = None
        if isinstance(loaded, dict):
            document = dict(loaded)
    document["api_token"] = config.token
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        # Before the token is written: an existing file may have had a wider mode, and a
        # platform that cannot restrict it must not receive the token at all.
        owner_only(path)
        json.dump(document, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def install_service(
    config: GatewayConfig,
    *,
    platform: str | None = None,
    system: bool = False,
    activate: bool = True,
) -> tuple[int, str, Path]:
    platform = platform or sys.platform
    if not is_loopback_bind(config.bind) and not config.token:
        # A unit bound off loopback must never start tokenless. The CLI refuses this too;
        # the generator refuses it as well so a direct caller cannot install one.
        return 1, "a non-loopback bind requires a deployment token", Path()
    write_token_document(config)
    if platform == "darwin":
        path = launchd_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(launchd_plist(config), encoding="utf-8")
        if activate:
            _run(["launchctl", "bootout", f"gui/{os.getuid()}/{SERVICE_LABEL}"])
            _run(["launchctl", "unload", str(path)])
            code, output = _run(["launchctl", "load", "-w", str(path)])
            if code != 0:
                return code, f"launchd file written but load failed: {output}", path
        return 0, f"installed launchd agent at {path}", path
    if platform.startswith("linux"):
        path = systemd_system_path() if system else systemd_user_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(systemd_unit(config, system=system), encoding="utf-8")
        if activate:
            if system:
                _run(["systemctl", "daemon-reload"])
                code, output = _run(["systemctl", "enable", "--now", SERVICE_NAME])
            else:
                _run(["systemctl", "--user", "daemon-reload"])
                code, output = _run(["systemctl", "--user", "enable", "--now", SERVICE_NAME])
            if code != 0:
                return code, f"systemd unit written but enable failed: {output}", path
        return 0, f"installed systemd unit at {path}", path
    if platform == "win32":
        path = windows_task_path()
        path.write_text(windows_task_xml(config), encoding="utf-8")
        if activate:
            code, output = _run(
                ["schtasks", "/Create", "/TN", SERVICE_NAME, "/XML", str(path), "/F"]
            )
            if code != 0:
                return code, f"task file written but registration failed: {output}", path
        return 0, f"installed scheduled task definition at {path}", path
    return 1, f"unsupported platform: {platform}", Path()


def uninstall_service(
    config: GatewayConfig,
    *,
    platform: str | None = None,
    system: bool = False,
) -> tuple[int, str, Path | None]:
    platform = platform or sys.platform
    if platform == "darwin":
        path = launchd_path()
        if path.exists():
            _run(["launchctl", "bootout", f"gui/{os.getuid()}/{SERVICE_LABEL}"])
            _run(["launchctl", "unload", str(path)])
            try:
                path.unlink()
            except OSError as exc:
                return 1, f"could not remove {path}: {exc}", path
        return 0, f"uninstalled launchd agent ({path})", path
    if platform.startswith("linux"):
        path = systemd_system_path() if system else systemd_user_path()
        if path.exists():
            if system:
                _run(["systemctl", "disable", "--now", SERVICE_NAME])
            else:
                _run(["systemctl", "--user", "disable", "--now", SERVICE_NAME])
            try:
                path.unlink()
            except OSError as exc:
                return 1, f"could not remove {path}: {exc}", path
        return 0, f"uninstalled systemd unit ({path})", path
    if platform == "win32":
        path = windows_task_path()
        _run(["schtasks", "/Delete", "/TN", SERVICE_NAME, "/F"])
        if path.exists():
            try:
                path.unlink()
            except OSError as exc:
                return 1, f"could not remove {path}: {exc}", path
        return 0, f"uninstalled scheduled task ({path})", path
    return 1, f"unsupported platform: {platform}", None


# Convenience aliases for tests and callers that look for generator-style names.
generate_launchd = launchd_plist
generate_launchd_plist = launchd_plist
generate_systemd = systemd_unit
generate_systemd_unit = systemd_unit
generate_windows_task = windows_task_xml
generate_windows_task_xml = windows_task_xml
