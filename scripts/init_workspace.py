#!/usr/bin/env python3
"""Create a private workspace from the starter templates.

    python3 scripts/init_workspace.py --name "Jane Doe" --country "Canada"

The workspace holds everything personal (rules, proof, proposals, config) and is ignored by git.
Existing files are never overwritten, so the command is safe to run again after an update.
"""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "templates" / "workspace"
TEXT_SUFFIXES = {".md", ".json", ".txt"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", help="your full name, as it should sign proposals")
    parser.add_argument("--country", help="the country on your Upwork profile")
    parser.add_argument("--org-uid", help="your Upwork freelancer org_uid (from the MCP's list_accounts)")
    parser.add_argument("--workspace", help="folder to create (default: workspace/ in this repo, "
                                            "or UPWORK_GTM_WORKSPACE)")
    args = parser.parse_args()

    target = Path(args.workspace or os.environ.get("UPWORK_GTM_WORKSPACE") or REPO_ROOT / "workspace")
    target = target.expanduser().resolve()
    first_name = args.name.split()[0] if args.name else None
    replacements = {
        "[YOUR NAME]": args.name, "Your Name": args.name,
        "[YOUR FIRST NAME]": first_name, "YourFirstName": first_name,
        "[YOUR COUNTRY]": args.country, "Your Country": args.country,
        "YOUR_FREELANCER_ORG_UID": args.org_uid,
    }

    created, kept = 0, 0
    for source in sorted(TEMPLATES.rglob("*")):
        if source.is_dir():
            continue
        destination = target / source.relative_to(TEMPLATES)
        if destination.exists():
            kept += 1
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix in TEXT_SUFFIXES:
            text = source.read_text(encoding="utf-8")
            for token, value in replacements.items():
                if value:
                    text = text.replace(token, value)
            destination.write_text(text, encoding="utf-8")
        else:
            shutil.copy2(source, destination)
        created += 1

    print(f"Workspace: {target}")
    print(f"Created {created} files, left {kept} existing files untouched.")
    print("Next: fill in every [BRACKETED] value, starting with AGENTS.md, config.json and")
    print("current/08-knowledge-base/. Then run: python3 automations/upwork/run_sweep.py --check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
