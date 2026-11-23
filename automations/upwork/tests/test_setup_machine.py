import tempfile
from pathlib import Path
import unittest
import zipfile

from automations.upwork.setup_machine import load_values, parse_env, validate


VALID_VALUES = {
    "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/test/value/path",
    "SLACK_BOT_TOKEN": "xoxb-test",
    "SLACK_APP_TOKEN": "xapp-test",
    "SLACK_CHANNEL_ID": "C012345",
    "SLACK_APPROVER_USER_ID": "U012345",
}


class SetupMachineTests(unittest.TestCase):
    def test_parse_and_validate_complete_environment(self):
        content = "\n".join(f"{name}={value}" for name, value in VALID_VALUES.items())
        parsed = parse_env(content)
        validate(parsed)
        self.assertEqual(parsed, VALID_VALUES)

    def test_load_values_from_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "environment.zip"
            content = "\n".join(f"{name}={value}" for name, value in VALID_VALUES.items())
            with zipfile.ZipFile(bundle, "w") as archive:
                archive.writestr("upwork-automation.env", content)
            self.assertEqual(load_values(bundle, None), VALID_VALUES)

    def test_rejects_missing_values(self):
        with self.assertRaisesRegex(ValueError, "Missing environment values"):
            validate({"SLACK_BOT_TOKEN": "xoxb-test"})


if __name__ == "__main__":
    unittest.main()
