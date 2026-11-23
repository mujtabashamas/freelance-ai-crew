#!/usr/bin/env python3
"""Configure and install the Socket Mode Slack proposal approval service."""

from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time
import urllib.request


try:
    from .workspace import CONFIG_PATH, WORKSPACE, load_profile
except ImportError:  # Direct execution from this directory.
    from workspace import CONFIG_PATH, WORKSPACE, load_profile

AUTOMATION_DIR = Path(__file__).resolve().parent
REPO_ROOT = AUTOMATION_DIR.parents[1]
ROOT = REPO_ROOT
SLACK_APP_DIR = AUTOMATION_DIR / "slack-app"
RUNTIME_DIR = AUTOMATION_DIR / "runtime"
LABEL = "com.aiovix.upwork-slack-approval"
PLIST_PATH = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
ACCOUNT = os.environ.get("USER", "mac")
SERVICES = {
    "bot_token": "com.aiovix.upwork-slack.bot-token",
    "app_token": "com.aiovix.upwork-slack.app-token",
    "channel_id": "com.aiovix.upwork-slack.channel-id",
    "approver_user_id": "com.aiovix.upwork-slack.approver-user-id",
}


def run(
    command: list[str],
    check: bool = True,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(command, text=True, check=check, capture_output=True, cwd=cwd)


def keychain_get(service: str) -> str | None:
    result = run(["security", "find-generic-password", "-a", ACCOUNT, "-s", service, "-w"], check=False)
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def keychain_set(service: str, value: str) -> None:
    run(["security", "add-generic-password", "-U", "-a", ACCOUNT, "-s", service, "-w", value])


def prompt_secret(label: str, prefix: str, service: str, replace: bool = False) -> str:
    existing = keychain_get(service)
    if existing and not replace:
        return existing
    value = getpass.getpass(f"{label}: ").strip()
    if not value.startswith(prefix):
        raise ValueError(f"{label} must start with {prefix}")
    keychain_set(service, value)
    return value


def prompt_identifier(label: str, service: str, supplied: str | None, prefixes: tuple[str, ...]) -> str:
    value = supplied or keychain_get(service) or input(f"{label}: ").strip()
    if not value.startswith(prefixes):
        raise ValueError(f"{label} has an unexpected format")
    keychain_set(service, value)
    return value


def slack_auth_test(bot_token: str) -> dict:
    request = urllib.request.Request(
        "https://slack.com/api/auth.test",
        headers={"Authorization": f"Bearer {bot_token}"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not payload.get("ok"):
        raise RuntimeError(f"Slack bot authentication failed: {payload.get('error', 'unknown error')}")
    return payload


def install_dependencies() -> None:
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("npm is required to install the Slack Bolt dependency")
    run([npm, "ci", "--omit=dev"], check=True, cwd=SLACK_APP_DIR)


def create_plist() -> None:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node was not found")
    python = shutil.which("python3") or "/usr/local/bin/python3"
    paths = [str(Path(node).parent), str(Path(python).parent), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": LABEL,
        "ProgramArguments": [node, str(SLACK_APP_DIR / "start.mjs")],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "ThrottleInterval": 10,
        "EnvironmentVariables": {
            "HOME": str(Path.home()),
            "USER": ACCOUNT,
            "PATH": ":".join(dict.fromkeys(paths)),
        },
        "StandardOutPath": str(RUNTIME_DIR / "slack-approval.stdout.log"),
        "StandardErrorPath": str(RUNTIME_DIR / "slack-approval.stderr.log"),
    }
    with PLIST_PATH.open("wb") as handle:
        plistlib.dump(payload, handle, sort_keys=True)


def launch() -> None:
    domain = f"gui/{os.getuid()}"
    run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
    run(["launchctl", "bootstrap", domain, str(PLIST_PATH)])
    run(["launchctl", "kickstart", "-k", f"{domain}/{LABEL}"])
    time.sleep(2)
    status = run(["launchctl", "print", f"{domain}/{LABEL}"], check=False)
    if status.returncode != 0:
        raise RuntimeError("Slack approval LaunchAgent did not load")


def install(args: argparse.Namespace) -> None:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if not config.get("scheduled_workflow_approved", False):
        raise RuntimeError("Upwork Slack listener is paused pending written workflow approval")
    bot_token = prompt_secret(
        "Slack bot token", "xoxb-", SERVICES["bot_token"], replace=args.replace_tokens
    )
    prompt_secret(
        "Slack app token", "xapp-", SERVICES["app_token"], replace=args.replace_tokens
    )
    channel = prompt_identifier("Slack channel ID", SERVICES["channel_id"], args.channel, ("C", "G"))
    approver = prompt_identifier(
        "Your personal Slack member ID", SERVICES["approver_user_id"], args.approver, ("U", "W")
    )
    identity = slack_auth_test(bot_token)
    install_dependencies()
    create_plist()
    launch()
    print(f"Slack bot: {identity.get('user')} in {identity.get('team')}")
    print(f"Approval channel: {channel}")
    print(f"Authorized approver: {approver}")
    print(f"Installed {LABEL}: {PLIST_PATH}")


def check() -> int:
    missing = [name for name, service in SERVICES.items() if not keychain_get(service)]
    domain = f"gui/{os.getuid()}/{LABEL}"
    loaded = run(["launchctl", "print", domain], check=False).returncode == 0
    print(f"Credentials: {'complete' if not missing else 'missing ' + ', '.join(missing)}")
    print(f"LaunchAgent: {'loaded' if loaded else 'not loaded'}")
    return 0 if not missing and loaded else 1


def uninstall() -> None:
    domain = f"gui/{os.getuid()}"
    run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
    PLIST_PATH.unlink(missing_ok=True)
    print(f"Removed {LABEL}. Keychain credentials were retained.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", help="Slack channel ID")
    parser.add_argument("--approver", help="personal Slack member ID allowed to submit")
    parser.add_argument(
        "--replace-tokens", action="store_true", help="privately prompt for and replace both Slack tokens"
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.uninstall:
        uninstall()
        return 0
    install(args)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, subprocess.CalledProcessError, OSError) as exc:
        print(f"Slack approval installation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
