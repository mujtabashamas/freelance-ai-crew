#!/usr/bin/env python3
"""Export the complete Upwork automation and local credentials to one transfer ZIP."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import zipfile


AUTOMATION_DIR = Path(__file__).resolve().parent
REPO_ROOT = AUTOMATION_DIR.parents[1]
DEFAULT_OUTPUT = AUTOMATION_DIR / "private" / "upwork-automation-complete.zip"
ACCOUNT = os.environ.get("USER", "mac")
KEYCHAIN_KEYS = {
    "SLACK_WEBHOOK_URL": "com.aiovix.upwork-sweep.slack",
    "SLACK_BOT_TOKEN": "com.aiovix.upwork-slack.bot-token",
    "SLACK_APP_TOKEN": "com.aiovix.upwork-slack.app-token",
    "SLACK_CHANNEL_ID": "com.aiovix.upwork-slack.channel-id",
    "SLACK_APPROVER_USER_ID": "com.aiovix.upwork-slack.approver-user-id",
}


def keychain_get(service: str) -> str | None:
    result = subprocess.run(
        ["security", "find-generic-password", "-a", ACCOUNT, "-s", service, "-w"],
        text=True,
        capture_output=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def tracked_bundle_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    return [REPO_ROOT / name for name in result.stdout.splitlines() if (REPO_ROOT / name).is_file()]


def export_bundle(output: Path) -> None:
    values = {name: keychain_get(service) for name, service in KEYCHAIN_KEYS.items()}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise RuntimeError(f"Missing Keychain values: {', '.join(missing)}")

    env_text = "\n".join(f"{name}={value}" for name, value in values.items()) + "\n"
    instructions = """Complete Upwork automation bundle

This ZIP contains the full tracked Upwork automation, its GTM rules and proof material, setup
instructions, and real Slack credentials. Transfer it privately and delete it after setup.

Recommended setup on the destination Mac:

1. Clone or pull this repository.
2. Place this ZIP at automations/upwork/private/upwork-automation-complete.zip.
3. From the repository root, run:

   python3 automations/upwork/setup_machine.py --bundle automations/upwork/private/upwork-automation-complete.zip

The automation uses Upwork MCP for marketplace and proposal actions. Slack alerts and approval
buttons use the bot, app, webhook, channel, and approver credentials included in this ZIP. A
separate Slack MCP connection is not required.
"""
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for source in tracked_bundle_files():
            archive.write(source, source.relative_to(REPO_ROOT))
        archive.writestr("automations/upwork/private/upwork-automation.env", env_text)
        archive.writestr("SETUP.txt", instructions)
    output.chmod(0o600)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    export_bundle(output)
    print(f"Created complete private automation bundle: {output}")
    print("This file is gitignored. Transfer it privately and delete it after import.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Export failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
