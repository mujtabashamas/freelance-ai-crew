import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from automations.upwork import setup_linux_slack


class LinuxSlackSetupTests(unittest.TestCase):
    def test_slack_proposal_runner_uses_defined_repository_directory(self):
        app_source = (setup_linux_slack.SLACK_APP_DIR / "app.mjs").read_text(encoding="utf-8")
        self.assertIn('const repoRoot = path.resolve(automationDir, "../..");', app_source)
        self.assertIn("cwd: repoRoot", app_source)
        self.assertNotIn("cwd: root", app_source)

    def test_user_service_is_interactive_only(self):
        with patch.object(setup_linux_slack.shutil, "which", return_value="/usr/bin/node"):
            unit = setup_linux_slack.unit_text()
        self.assertIn("AIOVIX_SLACK_LISTENER_ENABLED=true", unit)
        self.assertIn("aiovix-upwork-slack.service", setup_linux_slack.SERVICE_NAME)
        self.assertNotIn("run_sweep.py", unit)
        self.assertNotIn("StartInterval", unit)

    def test_credentials_file_is_owner_only(self):
        with tempfile.TemporaryDirectory() as directory:
            config_dir = Path(directory) / "config"
            env_file = config_dir / "upwork-slack.env"
            with patch.object(setup_linux_slack, "CONFIG_DIR", config_dir), patch.object(
                setup_linux_slack, "ENV_FILE", env_file
            ):
                setup_linux_slack.write_credentials({"SLACK_BOT_TOKEN": "xoxb-test"})
            self.assertEqual(config_dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(env_file.read_text(encoding="utf-8"), "SLACK_BOT_TOKEN=xoxb-test\n")


if __name__ == "__main__":
    unittest.main()
