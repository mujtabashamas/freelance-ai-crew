#!/usr/bin/env python3
"""Install the interactive Upwork Slack listener as a Linux user service."""

from __future__ import annotations

import getpass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request


try:
    from .workspace import CONFIG_PATH, WORKSPACE, load_profile
except ImportError:  # Direct execution from this directory.
    from workspace import CONFIG_PATH, WORKSPACE, load_profile

AUTOMATION_DIR = Path(__file__).resolve().parent
SLACK_APP_DIR = AUTOMATION_DIR / "slack-app"
MCP_CLIENT_DIR = AUTOMATION_DIR / "mcp-client"
CONFIG_DIR = Path.home() / ".config/aiovix"
ENV_FILE = CONFIG_DIR / "upwork-slack.env"
UNIT_DIR = Path.home() / ".config/systemd/user"
UNIT_FILE = UNIT_DIR / "aiovix-upwork-slack.service"
SERVICE_NAME = "aiovix-upwork-slack.service"
REQUIRED = (
    ("SLACK_BOT_TOKEN", "xoxb-", True),
    ("SLACK_APP_TOKEN", "xapp-", True),
    ("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/", True),
    ("SLACK_CHANNEL_ID", ("C", "G"), False),
    ("SLACK_APPROVER_USER_ID", ("U", "W"), False),
)


def run(command: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, text=True, capture_output=True, check=False)


def read_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for name, prefix, secret in REQUIRED:
        prompt = f"{name}: "
        value = (getpass.getpass(prompt) if secret else input(prompt)).strip()
        prefixes = (prefix,) if isinstance(prefix, str) else prefix
        if not value.startswith(prefixes) or "\n" in value or "\r" in value:
            raise ValueError(f"{name} has an invalid format")
        values[name] = value
    return values


def validate_bot_token(token: str) -> str:
    request = urllib.request.Request(
        "https://slack.com/api/auth.test",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(f"Slack bot authentication failed: {result.get('error', 'unknown error')}")
    return f"{result.get('user', 'bot')} in {result.get('team', 'workspace')}"


def write_credentials(values: dict[str, str]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.chmod(0o700)
    temporary = ENV_FILE.with_suffix(".env.tmp")
    lines = [f"{name}={value}" for name, value in values.items()]
    with temporary.open("w", encoding="utf-8") as handle:
        os.chmod(temporary, 0o600)
        handle.write("\n".join(lines) + "\n")
    temporary.replace(ENV_FILE)
    ENV_FILE.chmod(0o600)


def unit_text() -> str:
    repo_root = AUTOMATION_DIR.parents[1]
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js is required")
    path = ":".join((str(Path.home() / ".local/bin"), str(Path(node).parent), "/usr/local/bin", "/usr/bin", "/bin"))
    return (
        "[Unit]\n"
        "Description=AIOVIX Upwork Slack approval listener (interactive only)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={repo_root}\n"
        f"EnvironmentFile={ENV_FILE}\n"
        "Environment=AIOVIX_SLACK_LISTENER_ENABLED=true\n"
        f"Environment=PATH={path}\n"
        f"ExecStart={node} {SLACK_APP_DIR / 'start.mjs'}\n"
        "Restart=on-failure\n"
        "RestartSec=10\n"
        "UMask=0077\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def install() -> None:
    if sys.platform != "linux":
        raise RuntimeError("This installer is for Linux")
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    for command in ("node", "npm", "systemctl"):
        if not shutil.which(command):
            raise RuntimeError(f"Missing required command: {command}")
    systemd = run(["systemctl", "--user", "is-system-running"])
    if systemd.returncode != 0:
        raise RuntimeError("The systemd user manager is unavailable for this login")

    values = read_values()
    identity = validate_bot_token(values["SLACK_BOT_TOKEN"])
    install_deps = run(["npm", "ci", "--omit=dev"], cwd=SLACK_APP_DIR)
    if install_deps.returncode != 0:
        raise RuntimeError(install_deps.stderr.strip() or "Could not install Slack app dependencies")
    install_mcp_deps = run(["npm", "ci", "--omit=dev"], cwd=MCP_CLIENT_DIR)
    if install_mcp_deps.returncode != 0:
        raise RuntimeError(install_mcp_deps.stderr.strip() or "Could not install Upwork MCP client dependencies")

    write_credentials(values)
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    UNIT_FILE.write_text(unit_text(), encoding="utf-8")
    UNIT_FILE.chmod(0o600)
    for command in (
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", SERVICE_NAME],
    ):
        result = run(command)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"Command failed: {' '.join(command)}")
    print(f"Slack bot authenticated: {identity}")
    print("Installed and started the interactive Slack listener for this user.")
    print("Scheduled Upwork polling remains disabled.")
    print(f"Local credentials file permissions: {oct(ENV_FILE.stat().st_mode & 0o777)}")


if __name__ == "__main__":
    try:
        install()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Linux Slack setup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
