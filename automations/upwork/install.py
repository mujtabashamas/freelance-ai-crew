#!/usr/bin/env python3
"""Install or remove the scheduled macOS LaunchAgent."""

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


try:
    from .workspace import CONFIG_PATH, WORKSPACE, load_profile
except ImportError:  # Direct execution from this directory.
    from workspace import CONFIG_PATH, WORKSPACE, load_profile

AUTOMATION_DIR = Path(__file__).resolve().parent
REPO_ROOT = AUTOMATION_DIR.parents[1]
ROOT = REPO_ROOT
RUNTIME_DIR = AUTOMATION_DIR / "runtime"
LABEL = "com.aiovix.upwork-sweep"
KEYCHAIN_SERVICE = "com.aiovix.upwork-sweep.slack"
PLIST_PATH = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def run(command: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(command, text=True, check=check, capture_output=True)


def store_webhook(webhook: str) -> None:
    if not webhook.startswith("https://hooks.slack.com/services/"):
        raise ValueError("Expected a Slack Incoming Webhook URL")
    run([
        "security", "add-generic-password", "-U", "-a", os.environ.get("USER", "mac"),
        "-s", KEYCHAIN_SERVICE, "-w", webhook,
    ])


def existing_webhook() -> str | None:
    result = run([
        "security", "find-generic-password", "-a", os.environ.get("USER", "mac"),
        "-s", KEYCHAIN_SERVICE, "-w",
    ], check=False)
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def create_plist(interval: int) -> None:
    python = shutil.which("python3") or "/usr/bin/python3"
    claude = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
    nvm_bin = str(Path(claude).parent)
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": LABEL,
        "ProgramArguments": [python, str(AUTOMATION_DIR / "run_sweep.py")],
        "WorkingDirectory": str(ROOT),
        "StartInterval": interval,
        "RunAtLoad": True,
        "ProcessType": "Background",
        "EnvironmentVariables": {
            "HOME": str(Path.home()),
            "PATH": f"{nvm_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "CLAUDE_BIN": claude,
        },
        "StandardOutPath": str(RUNTIME_DIR / "launchd.stdout.log"),
        "StandardErrorPath": str(RUNTIME_DIR / "launchd.stderr.log"),
    }
    with PLIST_PATH.open("wb") as handle:
        plistlib.dump(payload, handle, sort_keys=True)


def install(webhook: str | None) -> None:
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        config = json.load(handle)
    if not config.get("scheduled_workflow_approved", False):
        raise RuntimeError("Scheduled Upwork workflow is paused pending written Upwork approval")
    if not webhook:
        webhook = existing_webhook() or getpass.getpass("Slack Incoming Webhook URL: ").strip()
    store_webhook(webhook)
    create_plist(int(config["interval_seconds"]))
    python = shutil.which("python3") or "/usr/bin/python3"
    test = subprocess.run(
        [python, str(AUTOMATION_DIR / "run_sweep.py"), "--notify-test"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if test.returncode != 0:
        raise RuntimeError(test.stderr.strip() or "Slack webhook test failed")
    domain = f"gui/{os.getuid()}"
    run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
    run(["launchctl", "bootstrap", domain, str(PLIST_PATH)])
    run(["launchctl", "kickstart", "-k", f"{domain}/{LABEL}"])
    print(f"Installed {LABEL}; it runs every {config['interval_seconds'] // 60} minutes.")
    print(f"LaunchAgent: {PLIST_PATH}")


def uninstall() -> None:
    domain = f"gui/{os.getuid()}"
    run(["launchctl", "bootout", domain, str(PLIST_PATH)], check=False)
    PLIST_PATH.unlink(missing_ok=True)
    print(f"Removed {LABEL}. The Slack webhook remains in Keychain.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--webhook", help="Slack Incoming Webhook URL; omit to enter it privately")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    if args.uninstall:
        uninstall()
    else:
        install(args.webhook)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Installation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
