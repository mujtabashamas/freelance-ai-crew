"""Tests run against a fixture workspace, never the freelancer's real one."""

import os
from pathlib import Path

os.environ["UPWORK_GTM_WORKSPACE"] = str(Path(__file__).resolve().parent / "fixtures" / "workspace")
