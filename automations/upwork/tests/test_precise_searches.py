import json
import datetime as dt
import unittest
from unittest.mock import patch

from automations.upwork import run_sweep
from automations.upwork.run_sweep import (
    collect_marketplace_snapshot,
    excluded_by_lane,
    parse_mcp_searches,
    saved_search_queries,
)


class PreciseSearchTests(unittest.TestCase):
    def test_parses_title_skills_exclude_and_experience(self):
        parsed = parse_mcp_searches(
            "title: full stack\nskills: CRM Automation, AI Automation\nexclude: WordPress, Wix\nexperience: Expert\n"
        )
        self.assertEqual(parsed["searches"], [
            {"title": "full stack", "experience_level": "expert"},
            {"skills": ["CRM Automation", "AI Automation"], "experience_level": "expert"},
        ])
        self.assertEqual(parsed["exclude"], ["wordpress", "wix"])

    def test_every_saved_lane_has_precise_searches(self):
        lanes = saved_search_queries()
        self.assertEqual([lane["id"] for lane in lanes], [f"0{n}" for n in range(1, 10)])
        for lane in lanes:
            self.assertTrue(lane["query"], lane["id"])
            self.assertTrue(lane.get("mcp_searches"), lane["id"])
            for search in lane["mcp_searches"]:
                self.assertTrue("title" in search or "skills" in search, lane["id"])

    def test_exclude_matches_title_case_insensitively(self):
        self.assertTrue(excluded_by_lane({"title": "Male Voiceover Narrator"}, ["voiceover"]))
        self.assertFalse(excluded_by_lane({"title": "AI voice agent for booking"}, ["voiceover"]))

    def test_collector_fans_out_lane_and_applies_excludes(self):
        now = dt.datetime(2026, 9, 29, 12, 0, tzinfo=dt.timezone.utc)
        cutoff = now - dt.timedelta(hours=12)
        lane = {
            "id": "07",
            "name": "Voice AI",
            "query": "unused",
            "mcp_searches": [{"title": "voice agent"}, {"skills": ["AI Voice Agent Development"]}],
            "exclude": ["voiceover"],
        }
        recent = "2026-09-29T10:00:00Z"
        page = {
            "jobs": [
                {"id": "1", "title": "AI voice agent for clinic booking", "published_date": recent,
                 "client": {"country": "United States"}},
                {"id": "2", "title": "Voiceover talent for ads", "published_date": recent,
                 "client": {"country": "United States"}},
            ],
            "hasMore": False,
        }
        calls_seen = []

        def fake_batch(calls, timeout=600):
            calls_seen.extend(calls)
            if calls and calls[0]["arguments"]["action"] == "get":
                return [{"can_apply": True, "data": {"marketplaceJobPosting": {
                    "id": call["arguments"]["params"]["id"]}}} for call in calls]
            return [page for _ in calls]

        with patch.object(run_sweep, "run_upwork_batch", side_effect=fake_batch):
            snapshot = collect_marketplace_snapshot(
                {"expected_searches_per_run": 1, "account_org_uid": "org", "excluded_client_countries": []},
                cutoff,
                [lane],
            )
        search_params = [c["arguments"]["params"] for c in calls_seen if c["arguments"]["action"] == "search"]
        self.assertIn({"title": "voice agent", "sort": "recency", "verified_payment_only": True, "limit": 10}, search_params)
        self.assertIn(
            {"skills": ["AI Voice Agent Development"], "sort": "recency", "verified_payment_only": True, "limit": 10},
            search_params,
        )
        self.assertEqual(snapshot["searches_completed"], 1)
        self.assertEqual(snapshot["unique_recent_jobs"], 1)
        self.assertEqual(snapshot["new_jobs_by_lane"], {"07": 1})


if __name__ == "__main__":
    unittest.main()


class OwnerSelectedTests(unittest.TestCase):
    def test_low_score_never_blocks_submission_but_decision_still_does(self):
        from automations.upwork.proposal_submission import validate_job
        config = {"minimum_score": 30}
        try:
            validate_job({"decision": "Apply", "total_score": 5, "proposal_count": 200}, config)
        except ValueError as exc:
            self.assertNotIn("score", str(exc))
            self.assertNotIn("proposals", str(exc))
        with self.assertRaisesRegex(ValueError, "Only jobs marked Apply"):
            validate_job({"decision": "Review", "total_score": 45}, config)


class QuickWinTests(unittest.TestCase):
    def test_score_and_proposal_count_never_gate(self):
        from automations.upwork.run_sweep import apply_application_quality_policy
        base = {"job_id": "q1", "decision": "Apply", "total_score": 23, "contract_type": "Fixed",
                "budget_summary": "$550 fixed", "invites": 0, "interviews": 0, "payment_verified": True}
        config = {"minimum_score": 30, "minimum_fixed_budget_usd": 500, "minimum_hourly_rate_usd": 25,
                  "quick_win_max_proposals": 25}
        low = {"qualified_jobs": [{**base, "quick_win": False, "proposal_count": 10}], "review_jobs": []}
        apply_application_quality_policy(low, config)
        self.assertEqual([job["job_id"] for job in low["qualified_jobs"]], ["q1"])
        crowded = {"qualified_jobs": [{**base, "quick_win": True, "proposal_count": 140}], "review_jobs": []}
        apply_application_quality_policy(crowded, config)
        self.assertEqual([job["job_id"] for job in crowded["qualified_jobs"]], ["q1"])

    def test_submission_accepts_quick_win(self):
        from automations.upwork.proposal_submission import validate_job
        try:
            validate_job({"decision": "Apply", "total_score": 23, "quick_win": True}, {"minimum_score": 30})
        except ValueError as exc:
            self.assertNotIn("proposal score", str(exc))

    def test_slack_card_labels_quick_win(self):
        from automations.upwork.run_sweep import format_slack_blocks
        job = {"url": "https://x", "title": "Site", "attack_class": "C", "total_score": 23,
               "budget_summary": "$550", "proposal_count": 10, "interviews": 0, "connects_cost": 13,
               "client_country": "Macao", "client_total_spend_usd": 300.0, "client_jobs_with_hires": 3,
               "buyer_evaluation": "b", "recommended_bid": "$500", "pricing_rationale": "p", "reason": "r",
               "closest_proof": "c", "job_id": "1", "quick_win": True}
        self.assertIn("QUICK WIN", json.dumps(format_slack_blocks(job)))
