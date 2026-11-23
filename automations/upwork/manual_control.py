#!/usr/bin/env python3
"""Control the Upwork sweep on this Mac.

`install` registers the alert-only sweep to start at every login (owner decision,
2026-11-19): one plist in ~/Library/LaunchAgents, a run every `interval_seconds`, and
the sweep itself exits outside `active_windows`. `uninstall` removes it.

`start` and `stop` are the older session-only mode: plists under ignored runtime/,
nothing registered at login, and the Slack approval listener loaded beside the sweep.
"""

from __future__ import annotations

import argparse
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
ROOT = AUTOMATION_DIR.parents[1]
RUNTIME_DIR = AUTOMATION_DIR / "runtime"
MANUAL_PLISTS_DIR = RUNTIME_DIR / "manual-launchd"
LABELS = ("com.aiovix.upwork-slack-approval", "com.aiovix.upwork-sweep")
SWEEP_LABEL = "com.aiovix.upwork-sweep"
KEYCHAIN_SERVICES = (
    "com.aiovix.upwork-slack.bot-token",
    "com.aiovix.upwork-slack.app-token",
    "com.aiovix.upwork-slack.channel-id",
    "com.aiovix.upwork-slack.approver-user-id",
)


def domain() -> str:
    return f"gui/{os.getuid()}"


def manual_plist(label: str) -> Path:
    return MANUAL_PLISTS_DIR / f"{label}.plist"


def login_plist(label: str) -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{label}.plist"


def run(command: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if check and result.returncode:
        raise RuntimeError(f"{' '.join(command)} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result


def loaded(label: str) -> bool:
    return run(["launchctl", "print", f"{domain()}/{label}"], check=False).returncode == 0


def require_credentials() -> None:
    account = os.environ.get("USER", "mac")
    missing = [service for service in KEYCHAIN_SERVICES if run([
        "security", "find-generic-password", "-a", account, "-s", service, "-w"
    ], check=False).returncode != 0]
    if missing:
        raise RuntimeError(f"Missing {len(missing)} Slack Keychain value(s); run setup before manual start")


def plist_payload(label: str, config: dict, python: str, node: str, claude: str,
                  scheduled: bool = False) -> dict:
    paths = [str(Path(node).parent), str(Path(python).parent), str(Path(claude).parent),
             "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    payload = {
        "Label": label,
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "ProcessType": "Background",
        "EnvironmentVariables": {
            "HOME": str(Path.home()),
            "USER": os.environ.get("USER", "mac"),
            "PATH": ":".join(dict.fromkeys(paths)),
            "CLAUDE_BIN": claude,
        },
    }
    if label == "com.aiovix.upwork-sweep":
        payload.update({
            "ProgramArguments": [python, str(AUTOMATION_DIR / "run_sweep.py")]
            + (["--scheduled"] if scheduled else []),
            "StartInterval": int(config["interval_seconds"]),
            "StandardOutPath": str(RUNTIME_DIR / "manual-sweep.stdout.log"),
            "StandardErrorPath": str(RUNTIME_DIR / "manual-sweep.stderr.log"),
        })
    else:
        payload.update({
            "ProgramArguments": [node, str(AUTOMATION_DIR / "slack-app/start.mjs")],
            "KeepAlive": True,
            "ThrottleInterval": 10,
            "StandardOutPath": str(RUNTIME_DIR / "manual-slack.stdout.log"),
            "StandardErrorPath": str(RUNTIME_DIR / "manual-slack.stderr.log"),
        })
    return payload


def start() -> None:
    unexpected = [label for label in LABELS if login_plist(label).exists()]
    if unexpected:
        raise RuntimeError("A login-autostart Upwork plist exists. Remove it before manual-only start")
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if all(loaded(label) for label in LABELS):
        print("Both Upwork services are already loaded for this login session.")
        return
    require_credentials()
    python = shutil.which("python3")
    node = shutil.which("node")
    claude = shutil.which("claude")
    if not all((python, node, claude)):
        raise RuntimeError("python3, node, and claude must be available on PATH")
    run([python, str(AUTOMATION_DIR / "run_sweep.py"), "--check"])
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    MANUAL_PLISTS_DIR.mkdir(parents=True, exist_ok=True)
    for label in LABELS:
        if loaded(label):
            continue
        path = manual_plist(label)
        with path.open("wb") as handle:
            plistlib.dump(plist_payload(label, config, python, node, claude), handle)
        run(["launchctl", "enable", f"{domain()}/{label}"])
        run(["launchctl", "bootstrap", domain(), str(path)])
        if not loaded(label):
            raise RuntimeError(f"{label} did not load")
        print(f"Started {label} for this login session.")
    print("No plist was installed in ~/Library/LaunchAgents. Run this command again after login.")


def stop() -> None:
    for label in reversed(LABELS):
        if loaded(label):
            run(["launchctl", "bootout", domain(), str(manual_plist(label))])
        run(["launchctl", "disable", f"{domain()}/{label}"])
        print(f"Stopped and disabled {label}.")


def install() -> None:
    """Register the alert-only sweep to start at login and run it now."""
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    python, node, claude = shutil.which("python3"), shutil.which("node"), shutil.which("claude")
    if not all((python, node, claude)):
        raise RuntimeError("python3, node, and claude must be available on PATH")
    run([python, str(AUTOMATION_DIR / "run_sweep.py"), "--check"])
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    for label in LABELS:  # replace anything a session-only start left loaded
        if loaded(label):
            run(["launchctl", "bootout", f"{domain()}/{label}"], check=False)
    path = login_plist(SWEEP_LABEL)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        plistlib.dump(plist_payload(SWEEP_LABEL, config, python, node, claude, scheduled=True), handle)
    run(["launchctl", "enable", f"{domain()}/{SWEEP_LABEL}"])
    run(["launchctl", "bootstrap", domain(), str(path)])
    if not loaded(SWEEP_LABEL):
        raise RuntimeError(f"{SWEEP_LABEL} did not load")
    windows = ", ".join(f"{start} to {end}" for start, end in config.get("active_windows", [])) or "all day"
    print(f"Installed {SWEEP_LABEL}: starts at login, runs every "
          f"{int(config['interval_seconds']) // 60} minutes, active {windows}.")
    print(f"LaunchAgent: {path}")


def uninstall() -> None:
    path = login_plist(SWEEP_LABEL)
    if loaded(SWEEP_LABEL):
        run(["launchctl", "bootout", f"{domain()}/{SWEEP_LABEL}"], check=False)
    path.unlink(missing_ok=True)
    print(f"Removed {SWEEP_LABEL}; it no longer starts at login.")


def status() -> None:
    for label in LABELS:
        print(f"{label}: {'loaded' if loaded(label) else 'not loaded'}; "
              f"login-autostart plist: {'PRESENT' if login_plist(label).exists() else 'absent'}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall", "start", "stop", "status"))
    action = parser.parse_args().action
    try:
        {"install": install, "uninstall": uninstall, "start": start, "stop": stop,
         "status": status}[action]()
    except RuntimeError as exc:
        print(f"Manual Upwork control failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
