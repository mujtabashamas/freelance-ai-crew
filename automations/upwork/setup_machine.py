#!/usr/bin/env python3
"""Configure the complete Upwork automation on another macOS machine."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


AUTOMATION_DIR = Path(__file__).resolve().parent
REPO_ROOT = AUTOMATION_DIR.parents[1]
ACCOUNT = os.environ.get("USER", "mac")
KEYCHAIN_KEYS = {
    "SLACK_WEBHOOK_URL": "com.aiovix.upwork-sweep.slack",
    "SLACK_BOT_TOKEN": "com.aiovix.upwork-slack.bot-token",
    "SLACK_APP_TOKEN": "com.aiovix.upwork-slack.app-token",
    "SLACK_CHANNEL_ID": "com.aiovix.upwork-slack.channel-id",
    "SLACK_APPROVER_USER_ID": "com.aiovix.upwork-slack.approver-user-id",
}
PREFIXES = {
    "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/",
    "SLACK_BOT_TOKEN": "xoxb-",
    "SLACK_APP_TOKEN": "xapp-",
}


def run(
    command: list[str],
    check: bool = True,
    cwd: Path = REPO_ROOT,
) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, text=True, capture_output=True, check=check)


def parse_env(content: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"Invalid environment line: {raw_line}")
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def load_values(bundle: Path | None, env_file: Path | None) -> dict[str, str]:
    if bundle:
        with zipfile.ZipFile(bundle) as archive:
            names = [name for name in archive.namelist() if name.endswith(".env")]
            if len(names) != 1:
                raise ValueError("Credential ZIP must contain exactly one .env file")
            return parse_env(archive.read(names[0]).decode("utf-8"))
    if env_file:
        return parse_env(env_file.read_text(encoding="utf-8"))
    raise ValueError("Provide --bundle or --env-file")


def validate(values: dict[str, str]) -> None:
    missing = [name for name in KEYCHAIN_KEYS if not values.get(name)]
    if missing:
        raise ValueError(f"Missing environment values: {', '.join(missing)}")
    for name, prefix in PREFIXES.items():
        if not values[name].startswith(prefix):
            raise ValueError(f"{name} has an invalid format")
    if not values["SLACK_CHANNEL_ID"].startswith(("C", "G")):
        raise ValueError("SLACK_CHANNEL_ID must start with C or G")
    if not values["SLACK_APPROVER_USER_ID"].startswith(("U", "W")):
        raise ValueError("SLACK_APPROVER_USER_ID must start with U or W")


def store_keychain(values: dict[str, str]) -> None:
    for name, service in KEYCHAIN_KEYS.items():
        run([
            "security", "add-generic-password", "-U", "-a", ACCOUNT,
            "-s", service, "-w", values[name],
        ])


def ensure_requirements() -> None:
    if sys.platform != "darwin":
        raise RuntimeError("The unattended service installer currently supports macOS only")
    missing = [name for name in ("python3", "node", "npm", "claude", "security", "launchctl") if not shutil.which(name)]
    if missing:
        raise RuntimeError(f"Missing required commands: {', '.join(missing)}")


def ensure_upwork_mcp() -> None:
    existing = run(["claude", "mcp", "get", "upwork"], check=False)
    if existing.returncode != 0:
        run(["claude", "mcp", "add", "--transport", "http", "--scope", "user", "upwork", "https://mcp.upwork.com/mcp"])
        print("Added the Upwork MCP server.")
    print("If Upwork is not authenticated, run /mcp in Claude Code and authenticate upwork")


def install_dependencies() -> None:
    for directory in (AUTOMATION_DIR / "mcp-client", AUTOMATION_DIR / "slack-app"):
        result = run(["npm", "ci", "--omit=dev"], check=False, cwd=directory)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"Could not install dependencies in {directory}")


def install_services() -> None:
    run([sys.executable, str(AUTOMATION_DIR / "install.py")])
    run([sys.executable, str(AUTOMATION_DIR / "install_slack_approval.py")])


def verify() -> None:
    tests = run([sys.executable, "-m", "unittest", "discover", "-s", "automations/upwork/tests", "-t", "."])
    print(tests.stdout.strip() or tests.stderr.strip())
    check = run([sys.executable, str(AUTOMATION_DIR / "run_sweep.py"), "--check"])
    print(check.stdout.strip())
    slack = run([sys.executable, str(AUTOMATION_DIR / "install_slack_approval.py"), "--check"])
    print(slack.stdout.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path, help="private ZIP created by export_env_bundle.py")
    source.add_argument("--env-file", type=Path, help="local environment file matching .env.example")
    parser.add_argument("--credentials-only", action="store_true", help="import credentials without starting services")
    args = parser.parse_args()

    ensure_requirements()
    values = load_values(
        args.bundle.expanduser().resolve() if args.bundle else None,
        args.env_file.expanduser().resolve() if args.env_file else None,
    )
    validate(values)
    store_keychain(values)
    print("Imported five Slack values into macOS Keychain.")
    ensure_upwork_mcp()
    install_dependencies()
    if args.credentials_only:
        print("Credentials imported; background services were not started.")
        return 0
    install_services()
    verify()
    print("Upwork automation setup is complete.")
    print("Slack delivery is configured through the imported bot and webhook credentials.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
