"""Where the freelancer's private workspace lives, and the profile values read from it.

The engine (this repository) holds no personal data. Everything about the freelancer, such as
rules, proof, proposals, tracking and `config.json`, lives in a workspace folder that git ignores.
By default that is `workspaces/upwork/` at the repository root; set `UPWORK_GTM_WORKSPACE` to use another
folder. Create one with `python3 scripts/init_workspace.py`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

AUTOMATION_DIR = Path(__file__).resolve().parent
REPO_ROOT = AUTOMATION_DIR.parents[1]
WORKSPACE = Path(os.environ.get("UPWORK_GTM_WORKSPACE") or REPO_ROOT / "workspaces" / "upwork").expanduser()
CONFIG_PATH = WORKSPACE / "config.json"


def load_profile() -> dict:
    """Profile values from the workspace config, with neutral defaults when it is missing."""
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    full_name = str(config.get("freelancer_name") or "the freelancer")
    return {
        "full_name": full_name,
        "sign_off_name": str(config.get("freelancer_sign_off") or full_name.split()[0]),
        "country": str(config.get("freelancer_country") or ""),
        "proof_names": tuple(config.get("proof_names") or ()),
        "portfolio_rules": tuple(
            (tuple(rule.get("keywords") or ()), tuple(rule.get("titles") or ()))
            for rule in config.get("portfolio_rules") or ()
        ),
        "portfolio_default_order": tuple(config.get("portfolio_default_order") or ()),
        "relevance_terms": tuple(config.get("relevance_terms") or ()),
    }
