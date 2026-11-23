import argparse
import datetime as dt
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from automations.upwork import run_on_demand


class OnDemandRunTests(unittest.TestCase):
    def test_selects_only_explicit_saved_searches(self):
        selected = run_on_demand.choose_searches(["08", "02", "08"], False)
        self.assertEqual([item["id"] for item in selected], ["02", "08"])

    def test_all_selects_nine_saved_searches(self):
        selected = run_on_demand.choose_searches(None, True)
        self.assertEqual(len(selected), 9)
        self.assertEqual([item["id"] for item in selected], [
            "01", "02", "03", "04", "05", "06", "07", "08", "09",
        ])

    def test_prunes_only_reports_older_than_thirty_days(self):
        now = dt.datetime(2026, 9, 26, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            reports = Path(directory)
            old = reports / "old.json"
            current = reports / "current.json"
            old.write_text("{}", encoding="utf-8")
            current.write_text("{}", encoding="utf-8")
            old_time = now.timestamp() - 31 * 86400
            current_time = now.timestamp() - 29 * 86400
            os.utime(old, (old_time, old_time))
            os.utime(current, (current_time, current_time))
            with patch.object(run_on_demand, "REPORTS_DIR", reports):
                self.assertEqual(run_on_demand.prune_reports(now), 1)
            self.assertFalse(old.exists())
            self.assertTrue(current.exists())

    def test_workflow_posts_apply_card_but_never_submits(self):
        args = argparse.Namespace(search=["08"], all=False, lookback_hours=1, dry_run=False)
        report = {
            "run_at": "2026-09-26T00:00:00Z",
            "cutoff": "2026-09-25T23:00:00Z",
            "searches_completed": 1,
            "unique_jobs_reviewed": 1,
            "qualified_jobs": [{"job_id": "job-1", "title": "Agent build"}],
            "review_jobs": [],
            "rejection_summary": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            config_path.write_text(
                '{"maximum_manual_lookback_seconds":43200,"maximum_alerts_per_run":10}',
                encoding="utf-8",
            )
            with patch.object(run_on_demand, "CONFIG_PATH", config_path), \
                    patch.object(run_on_demand, "RUNTIME_DIR", Path(directory)), \
                    patch.object(run_on_demand, "collect_marketplace_snapshot", return_value={}), \
                    patch.object(run_on_demand, "render_prompt", return_value="prompt"), \
                    patch.object(run_on_demand, "run_evaluator", return_value=report), \
                    patch.object(run_on_demand, "enrich_location_evidence"), \
                    patch.object(run_on_demand, "apply_application_quality_policy"), \
                    patch.object(run_on_demand, "validate_report"), \
                    patch.object(run_on_demand, "save_report", return_value=run_on_demand.REPO_ROOT / "report.json"), \
                    patch.object(run_on_demand, "prune_reports"), \
                    patch.object(run_on_demand, "load_json", return_value={"notified_job_ids": []}), \
                    patch.object(run_on_demand, "write_json_atomic") as write_state, \
                    patch.object(run_on_demand, "get_slack_bot_config", return_value=("token", "channel")), \
                    patch.object(run_on_demand, "post_to_slack_bot") as post, \
                    patch.object(run_on_demand, "format_slack_blocks", return_value=[]):
                result = run_on_demand.run_workflow(args)
        self.assertEqual(result["slack_alerts"], 1)
        self.assertEqual(result["new_alerts"], 1)
        self.assertFalse(result["submitted"])
        post.assert_called_once()
        write_state.assert_called_once()

    def test_previous_alert_is_not_posted_again(self):
        args = argparse.Namespace(search=["08"], all=False, lookback_hours=1, dry_run=False)
        report = {
            "unique_jobs_reviewed": 1,
            "qualified_jobs": [{"job_id": "job-1", "title": "Agent build"}],
            "review_jobs": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            config_path.write_text(
                '{"maximum_manual_lookback_seconds":43200,"maximum_alerts_per_run":10}',
                encoding="utf-8",
            )
            with patch.object(run_on_demand, "CONFIG_PATH", config_path), \
                    patch.object(run_on_demand, "RUNTIME_DIR", Path(directory)), \
                    patch.object(run_on_demand, "collect_marketplace_snapshot", return_value={}), \
                    patch.object(run_on_demand, "render_prompt", return_value="prompt"), \
                    patch.object(run_on_demand, "run_evaluator", return_value=report), \
                    patch.object(run_on_demand, "enrich_location_evidence"), \
                    patch.object(run_on_demand, "apply_application_quality_policy"), \
                    patch.object(run_on_demand, "validate_report"), \
                    patch.object(run_on_demand, "save_report", return_value=run_on_demand.REPO_ROOT / "report.json"), \
                    patch.object(run_on_demand, "prune_reports"), \
                    patch.object(run_on_demand, "load_json", return_value={"notified_job_ids": ["job-1"]}), \
                    patch.object(run_on_demand, "write_json_atomic"), \
                    patch.object(run_on_demand, "get_slack_bot_config", return_value=("token", "channel")), \
                    patch.object(run_on_demand, "get_slack_webhook", return_value=None), \
                    patch.object(run_on_demand, "post_to_slack_bot") as post:
                result = run_on_demand.run_workflow(args)
        self.assertEqual(result["qualified"], 1)
        self.assertEqual(result["new_alerts"], 0)
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
