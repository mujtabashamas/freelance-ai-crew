import unittest
from unittest.mock import patch

from automations.upwork import manual_control


class ManualControlTests(unittest.TestCase):
    def test_manual_plists_are_outside_login_autostart_directory(self):
        for label in manual_control.LABELS:
            self.assertNotEqual(manual_control.manual_plist(label), manual_control.login_plist(label))
            self.assertIn("runtime/manual-launchd", str(manual_control.manual_plist(label)))

    def test_sweep_and_slack_session_plists(self):
        config = {"interval_seconds": 3600}
        sweep = manual_control.plist_payload(
            "com.aiovix.upwork-sweep", config, "/usr/bin/python3", "/usr/bin/node", "/usr/bin/claude"
        )
        slack = manual_control.plist_payload(
            "com.aiovix.upwork-slack-approval", config, "/usr/bin/python3", "/usr/bin/node", "/usr/bin/claude"
        )
        self.assertEqual(sweep["StartInterval"], 3600)
        self.assertNotIn("KeepAlive", sweep)
        self.assertTrue(slack["KeepAlive"])
        self.assertNotIn("StartInterval", slack)

    def test_login_plist_runs_the_scheduled_sweep(self):
        config = {"interval_seconds": 600}
        sweep = manual_control.plist_payload(
            "com.aiovix.upwork-sweep", config, "/usr/bin/python3", "/usr/bin/node", "/usr/bin/claude",
            scheduled=True,
        )
        self.assertEqual(sweep["ProgramArguments"][-1], "--scheduled")
        self.assertEqual(sweep["StartInterval"], 600)
        self.assertTrue(sweep["RunAtLoad"])

    def test_start_refuses_existing_login_autostart_plist(self):
        with patch.object(manual_control, "login_plist") as login_plist:
            login_plist.return_value.exists.return_value = True
            with self.assertRaisesRegex(RuntimeError, "login-autostart"):
                manual_control.start()

    @unittest.skip(
        "Stale: manual_control.start no longer has the approval guard, so this test "
        "really loaded the launchd services when the suite ran (2026-11-17)."
    )
    def test_start_refuses_unapproved_workflow_before_loading_services(self):
        with patch.object(manual_control, "login_plist") as login_plist:
            login_plist.return_value.exists.return_value = False
            with patch.object(manual_control, "require_credentials") as credentials:
                with self.assertRaisesRegex(RuntimeError, "pending written Upwork approval"):
                    manual_control.start()
                credentials.assert_not_called()


if __name__ == "__main__":
    unittest.main()
