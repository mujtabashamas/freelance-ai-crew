import datetime as dt
import os
import subprocess
import unittest
from unittest.mock import patch

from automations.upwork.run_sweep import (
    all_search_definitions,
    apply_application_quality_policy,
    calculate_cutoff,
    enrich_location_evidence,
    format_slack_blocks,
    format_slack_message,
    location_summary,
    posted_budget_meets_minimum,
    run_upwork_batch,
    format_review_blocks,
    unseen_review_jobs,
    unseen_jobs,
    validate_report,
    validate_proposal_copy,
    validate_screening_answers,
)
from automations.upwork import run_sweep


class SweepTests(unittest.TestCase):
    def test_evaluator_environment_uses_current_runtime_and_strips_slack_secrets(self):
        secret_names = (
            "SLACK_WEBHOOK_URL", "SLACK_BOT_TOKEN", "SLACK_APP_TOKEN",
            "SLACK_CHANNEL_ID", "SLACK_APPROVER_USER_ID",
        )
        with patch.dict(os.environ, {**{name: "secret" for name in secret_names}, "PATH": "/usr/bin"}), \
                patch.object(run_sweep, "find_claude", return_value="/opt/node/bin/claude"), \
                patch.object(run_sweep.shutil, "which", return_value="/opt/node/bin/node"):
            environment = run_sweep.evaluator_environment()
        self.assertTrue(environment["PATH"].startswith("/opt/node/bin:"))
        self.assertTrue(all(name not in environment for name in secret_names))

    def test_scheduled_definition_has_nine_lanes_plus_personalized_feed(self):
        searches = all_search_definitions()
        self.assertEqual(len(searches), 10)
        self.assertEqual(searches[-1]["kind"], "smart_search")

    def test_quiet_scheduled_sweep_skips_claude(self):
        import tempfile
        from pathlib import Path
        snapshot = {"searches_completed": 10, "unique_recent_jobs": 0, "candidate_jobs": 0,
                    "search_results": [], "full_job_records": []}
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            with patch("sys.argv", ["run_sweep.py", "--dry-run"]), \
                    patch.object(run_sweep, "RUNTIME_DIR", runtime), \
                    patch.object(run_sweep, "REPORTS_DIR", runtime / "reports"), \
                    patch.object(run_sweep, "STATE_PATH", runtime / "state.json"), \
                    patch.object(run_sweep, "LOCK_PATH", runtime / "sweep.lock"), \
                    patch.object(run_sweep, "get_slack_webhook", return_value=None), \
                    patch.object(run_sweep, "get_slack_bot_config", return_value=None), \
                    patch.object(run_sweep, "collect_marketplace_snapshot", return_value=snapshot), \
                    patch.object(run_sweep, "run_evaluator") as evaluator:
                result = run_sweep.main()
            evaluator.assert_not_called()
            self.assertIn(result, (0, None))

    def test_collector_reconnects_after_transient_fetch_failure(self):
        failed = subprocess.CompletedProcess([], 1, "", "mcp-remote: fetch failed")
        succeeded = subprocess.CompletedProcess([], 0, '{"results":[{"content":[{"type":"text","text":"{}"}]}]}', "")
        with patch("automations.upwork.run_sweep.subprocess.run", side_effect=[failed, succeeded]) as run:
            with patch("automations.upwork.run_sweep.time.sleep"):
                self.assertEqual(run_upwork_batch([{"name": "upwork__find_jobs"}]), [{}])
        self.assertEqual(run.call_count, 2)

    def test_crowded_hold_preserves_fixed_price_opportunity(self):
        report = {"qualified_jobs": [
            {"job_id": "crowded", "proposal_count": 74, "invites": 0, "interviews": 0},
            {"job_id": "fixed", "proposal_count": 12, "invites": 0,
             "interviews": 0, "contract_type": "Fixed", "budget_summary": "$1,500 fixed",
             "total_score": 35, "recommended_bid": 1500},
        ], "rejection_summary": []}
        apply_application_quality_policy(report)
        self.assertEqual([j["job_id"] for j in report["qualified_jobs"]], ["fixed"])
        self.assertIn("crowded", report["rejection_summary"][0])

    def test_adjacent_proof_cannot_inflate_score(self):
        job = {"job_id": "1", "proposal_count": 12, "invites": 0, "interviews": 0,
            "contract_type": "Fixed", "budget_summary": "$1,500 fixed", "proof_match_kind": "adjacent",
            "proof_match_score": 10, "niche_fit_score": 8, "client_quality_score": 7,
            "competition_quality_score": 6, "contract_upside_score": 7, "total_score": 38}
        report = {"qualified_jobs": [job]}
        apply_application_quality_policy(report)
        self.assertEqual(job["proof_match_score"], 6)
        self.assertEqual(job["total_score"], 34)
        self.assertEqual([item["job_id"] for item in report["qualified_jobs"]], ["1"])

    def test_honest_none_answer_does_not_require_matching_past_work(self):
        report = {"qualified_jobs": [{"job_id": "1", "proposal_count": 5,
            "invites": 0, "interviews": 0, "contract_type": "Fixed",
            "budget_summary": "$500 fixed", "total_score": 30,
            "proof_match_kind": "unknown", "screening_evidence_complete": False,
            "screening_answers": [{"question": "Certifications?", "answer": "None."}]}]}
        apply_application_quality_policy(report)
        self.assertEqual([job["job_id"] for job in report["qualified_jobs"]], ["1"])

    def test_internal_bookkeeping_is_held(self):
        report = {"qualified_jobs": [{"job_id": "1", "proposal_count": 6,
            "screening_answers": [{"answer": "The verified project record does not document this."}]}]}
        apply_application_quality_policy(report)
        self.assertEqual(report["qualified_jobs"], [])

    def test_unknown_competition_is_not_assumed_zero(self):
        report = {"qualified_jobs": [{"job_id": "1"}]}
        apply_application_quality_policy(report)
        self.assertEqual(report["qualified_jobs"], [])

    def test_fifty_proposals_and_direct_method_answer_remain_eligible(self):
        report = {"qualified_jobs": [{"job_id": "1", "proposal_count": 50, "invites": 0,
            "interviews": 0, "contract_type": "Fixed", "budget_summary": "$500 fixed", "total_score": 30,
            "screening_answers": [{"answer": "I would test cross-tenant reads and writes."}]}]}
        apply_application_quality_policy(report)
        self.assertEqual(len(report["qualified_jobs"]), 1)

    def valid_report(self):
        return {
            "searches_completed": 12,
            "review_jobs": [],
            "qualified_jobs": [
                {
                    "job_id": "1",
                    "decision": "Apply",
                    "total_score": 40,
                    "client_country": "United States",
                    "preferred_locations": [],
                    "location_required": False,
                    "location_evidence": "confirmed",
                    "payment_verified": True,
                    "invites": 0,
                    "interviews": 0,
                    "proposal_count": 12,
                    "contract_type": "Fixed",
                    "budget_summary": "$500 fixed",
                    "client_jobs_with_hires": 1,
                    "client_relevant_posting_evidence": "",
                    "buyer_evaluation": "Established buyer seeking a bounded technical engagement.",
                    "pricing_rationale": "Matches the requested seniority and stated range.",
                    "proposal": (
                        "Hi,\n\nThe first useful step is defining the failure cases before implementation. "
                        "I built Northwind Docs, a document intelligence system with structured extraction, "
                        "source citations, access controls, and evaluation workflows. I would use the "
                        "same evidence-first discipline here, beginning with representative inputs and "
                        "verified outputs before optimizing the pipeline. Could we review the source "
                        "material and expected output together on a short Upwork call?\n\nBest,\nAlex"
                    ),
                    "screening_question_count": 0,
                    "screening_answers": [],
                }
            ],
        }

    def validation_config(self):
        return {
            "expected_searches_per_run": 12,
            "maximum_alerts_per_run": 10,
            "maximum_review_alerts_per_run": 0,
            "maximum_review_jobs_per_run": 20,
            "minimum_score": 30,
            "minimum_review_score": 30,
            "maximum_client_invites": 0,
            "minimum_hourly_rate_usd": 25,
            "minimum_fixed_budget_usd": 500,
            "excluded_client_countries": ["Pakistan", "India"],
        }

    def test_incomplete_search_run_is_rejected(self):
        report = {"searches_completed": 0, "qualified_jobs": []}
        config = {"expected_searches_per_run": 9}
        with self.assertRaisesRegex(ValueError, "completed 0 of 9 searches"):
            validate_report(report, config)

    def test_cutoff_never_exceeds_maximum_lookback(self):
        now = dt.datetime(2026, 9, 7, 12, 0, tzinfo=dt.timezone.utc)
        config = {"maximum_lookback_seconds": 7200}
        state = {"last_completed_at": "2026-09-01T00:00:00Z"}
        self.assertEqual(calculate_cutoff(config, state, now), now - dt.timedelta(hours=2))

    def test_posted_budget_minimums_and_unknown_budget(self):
        config = self.validation_config()
        self.assertTrue(posted_budget_meets_minimum(
            {"contract_type": "Hourly", "budget_summary": "$20-$25/hour"}, config))
        self.assertFalse(posted_budget_meets_minimum(
            {"contract_type": "Hourly", "budget_summary": "$20-$24/hour"}, config))
        self.assertTrue(posted_budget_meets_minimum(
            {"contract_type": "Fixed", "budget_summary": "$500 fixed"}, config))
        self.assertFalse(posted_budget_meets_minimum(
            {"contract_type": "Fixed", "budget_summary": "Not specified"}, config))

    def test_unknown_or_positive_interviews_cannot_be_ready(self):
        for interviews in (None, 1):
            report = self.valid_report()
            report["qualified_jobs"][0]["interviews"] = interviews
            with self.assertRaisesRegex(ValueError, "interviews"):
                validate_report(report, self.validation_config())

    def test_only_zero_client_invites_are_allowed(self):
        report = self.valid_report()
        validate_report(report, self.validation_config())
        report["qualified_jobs"][0]["invites"] = 1
        with self.assertRaisesRegex(ValueError, "invites limit"):
            validate_report(report, self.validation_config())

    def test_configured_score_is_used_after_proof_cap(self):
        job = {"job_id": "1", "proposal_count": 12, "invites": 0,
            "interviews": 0, "contract_type": "Fixed", "budget_summary": "$500 fixed",
            "proof_match_kind": "adjacent", "proof_match_score": 10,
            "niche_fit_score": 8, "client_quality_score": 7,
            "competition_quality_score": 6, "contract_upside_score": 7,
            "total_score": 38, "payment_verified": True,
            "client_country": "United States"}
        report = {"qualified_jobs": [job], "review_jobs": []}
        apply_application_quality_policy(report, self.validation_config())
        self.assertEqual(job["total_score"], 34)
        self.assertEqual(len(report["qualified_jobs"]), 1)

    def test_unknown_competition_stays_internal_review_even_with_direct_proof(self):
        job = {"job_id": "1", "url": "https://upwork.com/jobs/1", "title": "Audit",
            "published_at": "2026-09-22T00:00:00Z", "total_score": 35,
            "proposal_count": None, "invites": 0, "payment_verified": True,
            "client_country": "United States", "closest_proof": "Security audit",
            "proof_match_kind": "direct"}
        report = {"qualified_jobs": [job], "review_jobs": []}
        apply_application_quality_policy(report, self.validation_config())
        self.assertEqual(report["qualified_jobs"], [])
        self.assertEqual(report["review_jobs"][0]["job_id"], "1")

    def test_missing_location_can_use_platform_eligibility_without_claiming_worldwide(self):
        report = self.valid_report()
        snapshot = {"full_job_records": [{"can_apply": True,
            "data": {"marketplaceJobPosting": {"id": "1"}}}]}
        enrich_location_evidence(report, snapshot)
        self.assertEqual(report["qualified_jobs"][0]["location_evidence"], "platform_eligible")
        self.assertIn("not returned", location_summary(report["qualified_jobs"][0]))
        validate_report(report, self.validation_config(), snapshot)

    def test_review_notification_does_not_hide_later_apply(self):
        report = {"review_jobs": [{"job_id": "1"}], "qualified_jobs": [{"job_id": "1"}]}
        state = {"notified_review_job_ids": ["1"], "notified_job_ids": []}
        self.assertEqual([job["job_id"] for job in unseen_jobs(report, state)], ["1"])
        self.assertEqual(unseen_review_jobs(report, state), [])

    def test_review_queue_deduplicates_and_retains_high_competition_items(self):
        def item(job_id, proposals, proof="direct"):
            return {"job_id": job_id, "url": "https://upwork.com/jobs/" + job_id,
                    "title": "Audit", "published_at": "2026-09-22T00:00:00Z",
                    "total_score": 35, "budget_summary": "$500 fixed",
                    "client_country": "United States", "payment_verified": True,
                    "can_apply": True, "proposal_count": proposals, "invites": 0,
                    "closest_proof": "Audit", "proof_match_kind": proof,
                    "review_reason": "Screening metadata missing", "proposal_draft": ""}
        report = {"qualified_jobs": [], "review_jobs": [item("1", 20), item("1", 20),
            item("2", 150), item("3", 70, "adjacent"), item("4", 70)]}
        apply_application_quality_policy(report, self.validation_config())
        self.assertEqual([job["job_id"] for job in report["review_jobs"]], ["1", "2", "4", "3"])
        validate_report({"searches_completed": 12, **report}, self.validation_config())

    def test_already_hired_job_is_not_recommended(self):
        report = self.valid_report()
        snapshot = {"full_job_records": [{
            "preferred_locations": {"countries": [], "location_required": False},
            "data": {"marketplaceJobPosting": {"id": "1", "activityStat": {
                "jobActivity": {"totalHired": 1}}}},
        }]}
        apply_application_quality_policy(report, self.validation_config(), snapshot)
        self.assertEqual(report["qualified_jobs"], [])
        self.assertEqual(report["review_jobs"], [])

    def test_required_foreign_location_is_rejected_from_live_record(self):
        report = self.valid_report()
        report["qualified_jobs"][0]["preferred_locations"] = ["United Kingdom"]
        report["qualified_jobs"][0]["location_required"] = True
        snapshot = {
            "full_job_records": [{
                "preferred_locations": {
                    "countries": ["United Kingdom"],
                    "location_required": True,
                },
                "data": {"marketplaceJobPosting": {"id": "1"}},
            }]
        }
        with self.assertRaisesRegex(ValueError, "Required location mismatch"):
            validate_report(report, self.validation_config(), snapshot)

    def test_required_location_without_countries_is_not_assumed_eligible(self):
        report = self.valid_report()
        snapshot = {"full_job_records": [{
            "preferred_locations": {"countries": [], "location_required": True},
            "data": {"marketplaceJobPosting": {"id": "1"}},
        }]}
        enrich_location_evidence(report, snapshot)
        with self.assertRaisesRegex(ValueError, "Required location is unknown"):
            validate_report(report, self.validation_config(), snapshot)

    def test_optional_foreign_preference_remains_visible(self):
        job = {"preferred_locations": ["United Kingdom"], "location_required": False}
        self.assertEqual(location_summary(job), "Eligible; United Kingdom preferred, not required")

    def test_live_location_evidence_overrides_ai_output(self):
        report = {"qualified_jobs": [{
            "job_id": "1",
            "preferred_locations": [],
            "location_required": False,
        }]}
        snapshot = {
            "full_job_records": [{
                "preferred_locations": {
                    "countries": ["United Kingdom"],
                    "location_required": True,
                },
                "data": {"marketplaceJobPosting": {"id": "1"}},
            }]
        }
        enrich_location_evidence(report, snapshot)
        self.assertEqual(report["qualified_jobs"][0]["preferred_locations"], ["United Kingdom"])
        self.assertTrue(report["qualified_jobs"][0]["location_required"])

    def test_unseen_jobs_deduplicates_notifications(self):
        report = {"qualified_jobs": [{"job_id": "1"}, {"job_id": "2"}]}
        state = {"notified_job_ids": ["1"]}
        self.assertEqual([job["job_id"] for job in unseen_jobs(report, state)], ["2"])

    def test_review_queue_is_saved_when_alert_capacity_is_zero(self):
        job = {
            "job_id": "1", "url": "https://upwork.com/jobs/1", "title": "Audit",
            "published_at": "2026-09-23T00:00:00Z", "total_score": 35,
            "proposal_count": None, "invites": 0, "payment_verified": True,
            "client_country": "United States", "closest_proof": "Security audit",
            "proof_match_kind": "adjacent",
        }
        config = {**self.validation_config(), "maximum_review_alerts_per_run": 0}
        report = {"qualified_jobs": [job], "review_jobs": []}
        apply_application_quality_policy(report, config)
        self.assertEqual(report["qualified_jobs"], [])
        self.assertEqual(len(report["review_jobs"]), 1)

    def test_screening_answers_must_match_question_count(self):
        complete = {
            "job_id": "1",
            "screening_question_count": 2,
            "screening_answers": [
                {"question": "First?", "answer": "Yes."},
                {"question": "Second?", "answer": "Confirmed."},
            ],
        }
        validate_screening_answers(complete)

        incomplete = {
            "job_id": "2",
            "screening_question_count": 2,
            "screening_answers": [{"question": "First?", "answer": "Yes."}],
        }
        with self.assertRaises(ValueError):
            validate_screening_answers(incomplete)

    def test_screening_answers_cannot_be_blank(self):
        job = {
            "job_id": "3",
            "screening_question_count": 1,
            "screening_answers": [{"question": "Question?", "answer": "  "}],
        }
        with self.assertRaises(ValueError):
            validate_screening_answers(job)

    def test_proposal_copy_requires_human_structure_and_verified_proof(self):
        valid = self.valid_report()["qualified_jobs"][0]
        validate_proposal_copy(valid)

        cases = {
            "praise-led opening": valid["proposal"].replace(
                "The first useful step", "Your emphasis on quality is exactly the right way. The first useful step"
            ),
            "unicode dash": valid["proposal"].replace("evidence-first", "evidence—first"),
            "missing proof": valid["proposal"].replace("Northwind Docs", "a previous project"),
            "missing question": valid["proposal"].replace("call?", "call."),
            "missing sign-off": valid["proposal"].replace("Best,\nAlex", "Thanks"),
        }
        for label, proposal in cases.items():
            with self.subTest(label=label), self.assertRaises(ValueError):
                validate_proposal_copy({**valid, "proposal": proposal})

    def test_slack_alert_contains_evaluation_but_not_application_copy(self):
        job = {
            "job_id": "123",
            "url": "https://www.upwork.com/jobs/~01",
            "title": "AI <Workflow>",
            "attack_class": "A",
            "total_score": 42,
            "budget_summary": "$40-$60/hr",
            "proposal_count": 8,
            "interviews": 0,
            "connects_cost": 18,
            "client_country": "United States",
            "preferred_locations": ["United Kingdom"],
            "location_required": False,
            "client_total_spend_usd": 12000,
            "client_jobs_with_hires": 14,
            "client_relevant_posting_evidence": "Prior full-stack and AI contracts.",
            "buyer_evaluation": "Senior buyer using a staged technical review to reduce delivery risk.",
            "recommended_bid": "$40/hr",
            "pricing_rationale": "Matches the public rate and requested senior ownership.",
            "reason": "Direct fit",
            "closest_proof": "Voice-to-CRM system",
            "proposal": "Hi,\n\nProposal text.\n\nBest,\nAlex",
            "screening_question_count": 0,
            "screening_answers": [],
        }
        message = format_slack_message(job)
        self.assertIn("AI &lt;Workflow&gt;", message)
        self.assertIn("42/50", message)
        self.assertIn("United Kingdom preferred, not required", message)
        self.assertIn("Buyer read", message)
        self.assertIn("Matches the public rate", message)
        self.assertNotIn("Proposal text", message)

        blocks = format_slack_blocks(job)
        rendered_blocks = str(blocks)
        self.assertNotIn("Proposal text", rendered_blocks)
        prepare_buttons = [
            element
            for block in blocks
            for element in block.get("elements", [])
            if element.get("action_id") == "proposal_prepare"
        ]
        self.assertEqual(len(prepare_buttons), 1)
        self.assertEqual(prepare_buttons[0]["value"], "123")
        self.assertEqual(prepare_buttons[0]["text"]["text"], "Make proposal")
        self.assertIn("does not submit", prepare_buttons[0]["confirm"]["text"]["text"])
        self.assertIn("four automatically ranked portfolio highlights", prepare_buttons[0]["confirm"]["text"]["text"])
        unknown_blocks = format_slack_blocks({**job, "proposal_count": None})
        self.assertIn("unknown proposals", str(unknown_blocks))


if __name__ == "__main__":
    unittest.main()
