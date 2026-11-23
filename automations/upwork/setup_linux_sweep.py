#!/usr/bin/env python3
"""Install the Upwork sweep as a systemd --user timer that runs every 15 minutes.

The timer fires on the quarter hour. Runs missed while the machine was asleep or off fire once
on wake. Each sweep covers everything since the last successful run (up to the configured
12-hour maximum), a lock file prevents overlapping runs, and a sweep never submits a proposal.

    python3 automations/upwork/setup_linux_sweep.py            # install and start
    python3 automations/upwork/setup_linux_sweep.py --remove   # stop and remove
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys


AUTOMATION_DIR = Path(__file__).resolve().parent
UNIT_DIR = Path.home() / ".config/systemd/user"
SERVICE = "aiovix-upwork-sweep.service"
TIMER = "aiovix-upwork-sweep.timer"
ENV_FILE = Path.home() / ".config/aiovix/upwork-slack.env"


def run(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, text=True, capture_output=True, check=False)


def unit_path_entries() -> str:
    entries = []
    for command in ("claude", "node", "python3"):
        located = shutil.which(command)
        if not located:
            raise RuntimeError(f"Missing required command on PATH: {command}")
        entries.append(str(Path(located).parent))
    entries += ["/usr/local/bin", "/usr/bin", "/bin"]
    return ":".join(dict.fromkeys(entries))


def service_text() -> str:
    python = shutil.which("python3")
    environment_file = f"EnvironmentFile={ENV_FILE}\n" if ENV_FILE.exists() else ""
    return f"""[Unit]
Description=AIOVIX Upwork sweep (read-only search, Claude drafting, Slack alerts)
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory={AUTOMATION_DIR.parents[1]}
{environment_file}Environment=PATH={unit_path_entries()}
ExecStart={python} {AUTOMATION_DIR / "run_sweep.py"}
TimeoutStartSec=50min
Nice=5
"""


def timer_text() -> str:
    return """[Unit]
Description=Run the AIOVIX Upwork sweep every 15 minutes and after wake

[Timer]
OnCalendar=*:0/15
Persistent=true
RandomizedDelaySec=30
Unit=aiovix-upwork-sweep.service

[Install]
WantedBy=timers.target
"""


def install() -> None:
    if sys.platform != "linux":
        raise RuntimeError("This installer is for Linux")
    if not shutil.which("systemctl"):
        raise RuntimeError("systemctl is required")
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    (UNIT_DIR / SERVICE).write_text(service_text(), encoding="utf-8")
    (UNIT_DIR / TIMER).write_text(timer_text(), encoding="utf-8")
    for command in (
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", TIMER],
    ):
        result = run(command)
        if result.returncode != 0:
            raise RuntimeError(f"{' '.join(command)} failed: {result.stderr.strip()}")
    print(run(["systemctl", "--user", "list-timers", TIMER, "--no-pager"]).stdout.strip())


def remove() -> None:
    run(["systemctl", "--user", "disable", "--now", TIMER])
    for name in (TIMER, SERVICE):
        (UNIT_DIR / name).unlink(missing_ok=True)
    run(["systemctl", "--user", "daemon-reload"])
    print("Upwork sweep timer removed.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--remove", action="store_true", help="stop and remove the timer")
    args = parser.parse_args()
    remove() if args.remove else install()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
