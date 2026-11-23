import datetime as dt
import json
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from pathlib import Path

from automations.upwork.proposal_submission import (
    auto_highlights,
    contains_job_reference,
    command_set_amount,
    find_report,
    parse_amount,
    preflight,
    proposal_text,
    require_interactive_confirmation,
    reject_unresolved,
    tracked_monthly_connects,
    preview_connects_total,
    validate_job,
    validate_discounted_bid,
    validate_pending,
    validate_slack_approval,
)


VALID_PROPOSAL = (
    "Hi,\n\nThe first useful step is defining the failure cases before implementation. "
    "I built Northwind Docs, a document intelligence system with structured extraction, source "
    "citations, access controls, and evaluation workflows. I would use the same evidence-first "
    "discipline here, beginning with representative inputs and verified outputs before optimizing "
    "the pipeline. Could we review the source material and expected output together on a short "
    "Upwork call?\n\nBest,\nAlex"
)


class ProposalSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.config = {"minimum_score": 30, "maximum_client_invites": 0,
                       "minimum_hourly_rate_usd": 25, "minimum_fixed_budget_usd": 500,
                       "excluded_client_countries": ["Pakistan", "India"]}
        self.job = {
            "job_id": "123",
            "decision": "Apply",
            "total_score": 40,
            "invites": 0,
            "interviews": 0,
            "proposal_count": 12,
            "contract_type": "Fixed",
            "budget_summary": "$500 fixed",
            "payment_verified": True,
            "client_country": "United States",
        }

    def test_job_must_pass_current_hard_gates(self):
        validate_job(self.job, self.config)
        validate_job({**self.job, "invites": 0}, self.config)
        with self.assertRaisesRegex(ValueError, "invite"):
            validate_job({**self.job, "invites": 1}, self.config)
        with self.assertRaisesRegex(ValueError, "interview"):
            validate_job({**self.job, "interviews": None}, self.config)
        validate_job({**self.job, "proposal_count": None}, self.config)  # counts never gate
        with self.assertRaisesRegex(ValueError, "posted budget"):
            validate_job({**self.job, "budget_summary": "$499 fixed"}, self.config)

    def test_live_preflight_rechecks_invites_and_required_location(self):
        details = {"can_apply": True, "data": {"marketplaceJobPosting": {
            "activityStat": {"jobActivity": {"invitesSent": 3}}}}}
        with patch("automations.upwork.proposal_submission.run_client", return_value=[details, {}, {}]):
            preflight("123", "org", 3)
        restricted = {**details, "preferred_locations": {
            "countries": ["United Kingdom"], "location_required": True}}
        with patch("automations.upwork.proposal_submission.run_client", return_value=[restricted, {}, {}]):
            with self.assertRaisesRegex(ValueError, "location"):
                preflight("123", "org", 3)
        unclear = {**details, "preferred_locations": {"countries": [], "location_required": True}}
        with patch("automations.upwork.proposal_submission.run_client", return_value=[unclear, {}, {}]):
            with self.assertRaisesRegex(ValueError, "allowed countries are missing"):
                preflight("123", "org", 3)
        crowded = {"can_apply": True, "data": {"marketplaceJobPosting": {
            "activityStat": {"jobActivity": {"invitesSent": 4}}}}}
        with patch("automations.upwork.proposal_submission.run_client", return_value=[crowded, {}, {}]):
            with self.assertRaisesRegex(ValueError, "invite"):
                preflight("123", "org", 3)
        hired = {"can_apply": True, "data": {"marketplaceJobPosting": {
            "activityStat": {"jobActivity": {"invitesSent": 0, "totalHired": 1}}}}}
        with patch("automations.upwork.proposal_submission.run_client", return_value=[hired, {}, {}]):
            with self.assertRaisesRegex(ValueError, "already hired"):
                preflight("123", "org", 3)

    def test_job_reference_is_found_in_nested_mcp_payload(self):
        self.assertTrue(contains_job_reference({"proposals": [{"job": {"id": "123"}}]}, "123"))
        self.assertFalse(contains_job_reference({"proposals": [{"job": {"id": "456"}}]}, "123"))

    def test_bid_is_inferred_from_recommended_bid(self):
        self.assertEqual(parse_amount("$40/hour"), 40.0)
        self.assertEqual(parse_amount("$1,500 fixed"), 1500.0)

    def test_hourly_bid_stays_below_client_rate(self):
        job = {"contract_type": "Hourly", "budget_summary": "$25-$40/hour"}
        validate_discounted_bid(job, 35)
        validate_discounted_bid(job, 30)
        with self.assertRaisesRegex(ValueError, "posted maximum"):
            validate_discounted_bid(job, 40)
        with self.assertRaisesRegex(ValueError, "posted range"):
            validate_discounted_bid(job, 20)

    def test_fixed_bid_requires_discount_from_posted_budget(self):
        job = {"contract_type": "Fixed", "budget_summary": "$5,000 fixed"}
        validate_discounted_bid(job, 4500)
        validate_discounted_bid(job, 4000)
        validate_discounted_bid(job, 4750)
        with self.assertRaisesRegex(ValueError, "posted budget"):
            validate_discounted_bid(job, 5000)
        with self.assertRaisesRegex(ValueError, "could not be verified"):
            validate_discounted_bid({**job, "budget_summary": "USD 5000 fixed"}, 4500)

    def test_explicit_edit_can_match_but_not_exceed_ceiling(self):
        hourly = {"contract_type": "Hourly", "budget_summary": "$25-$40/hour"}
        fixed = {"contract_type": "Fixed", "budget_summary": "$5,000 fixed"}
        validate_discounted_bid(hourly, 40, allow_ceiling=True)
        validate_discounted_bid(fixed, 5000, allow_ceiling=True)
        with self.assertRaisesRegex(ValueError, "maximum"):
            validate_discounted_bid(hourly, 41, allow_ceiling=True)
        with self.assertRaisesRegex(ValueError, "budget"):
            validate_discounted_bid(fixed, 5001, allow_ceiling=True)

    def test_local_monthly_connects_are_labeled_as_maximum_commitment(self):
        with tempfile.TemporaryDirectory() as directory:
            receipt = {"submitted_at": "2026-09-25T10:00:00Z",
                       "upwork_preview": {"connects_cost": 20}, "boost_connects": 5}
            (Path(directory) / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
            with patch("automations.upwork.proposal_submission.RECEIPTS_DIR", Path(directory)):
                self.assertEqual(tracked_monthly_connects(dt.datetime(2026, 9, 25, tzinfo=dt.timezone.utc)), 25)
        self.assertEqual(preview_connects_total({"upwork_preview": {"connects_cost": 18}, "boost_connects": 3}), 21)

    def test_slack_amount_edit_creates_a_fresh_unsubmitted_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            pending_path = Path(directory) / "pending.json"
            pending = {
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "preview_id": "old", "job_id": "123", "job_title": "Test",
                "job_url": "https://upwork.com/jobs/123", "report": "report.json",
                "amount": 450, "cover_letter": "Hi,", "answers": [],
                "attachments": [], "certificate_ids": [], "portfolio_project_ids": [],
                "boost_connects": None, "upwork_preview": {"preview_id": "old"},
                "slack_approval": {"token": "old-token"},
            }
            pending_path.write_text(json.dumps(pending), encoding="utf-8")
            with patch("automations.upwork.proposal_submission.PENDING_PATH", pending_path), \
                 patch("automations.upwork.proposal_submission.selected_job", return_value=(
                     {"account_org_uid": "org"}, Path("report.json"),
                     {"contract_type": "Fixed", "budget_summary": "$500 fixed"})), \
                 patch("automations.upwork.proposal_submission.run_bridge", return_value=[{
                     "preview_id": "new", "connects_cost": 18}]) as bridge, \
                 patch("automations.upwork.proposal_submission.print_pending"):
                command_set_amount(SimpleNamespace(amount=500))
            updated = json.loads(pending_path.read_text(encoding="utf-8"))
            self.assertEqual(updated["amount"], 500)
            self.assertEqual(updated["preview_id"], "new")
            self.assertNotIn("slack_approval", updated)
            self.assertEqual(bridge.call_args.args[0][0]["arguments"]["params"]["charged_amount"], 500)

    def test_confirmation_requires_tty_and_exact_phrase(self):
        require_interactive_confirmation(True, "I CONFIRM")
        with self.assertRaisesRegex(ValueError, "interactive terminal"):
            require_interactive_confirmation(False, "I CONFIRM")
        with self.assertRaisesRegex(ValueError, "did not match"):
            require_interactive_confirmation(True, "yes")

    def test_unresolved_application_text_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unresolved marker"):
            reject_unresolved("TODO: add the provider name.", "answer")

    def test_screening_answers_are_removed_from_cover_letter(self):
        job = {
            "job_id": "123",
            "proposal": VALID_PROPOSAL + "\n\nAnswers to your questions:\n\n1. A dedicated answer.",
        }
        self.assertEqual(
            proposal_text(job, None, strip_answer_section=True),
            VALID_PROPOSAL,
        )

    def test_questions_without_screening_fields_stay_in_cover_letter(self):
        text = VALID_PROPOSAL.replace(
            "Could we review",
            "The requested implementation detail is included here. Could we review",
        )
        self.assertEqual(proposal_text({"job_id": "123", "proposal": text}, None), text)

    def test_honest_confirmation_disclosure_is_allowed(self):
        reject_unresolved("The exact provider requires confirmation.", "answer")

    def test_fintech_jobs_select_four_portfolio_highlights(self):
        job = {"title": "Django/PostgreSQL Payments Layer Engineer", "closest_proof": "Fintech lending"}
        payload = {
            "portfolio_projects": [
                {"id": "trading", "title": "FinTech Trading Platform | Real-Time Dashboard (Full-Stack)"},
                {"id": "finance", "title": "FinTech SaaS Platform | Financial Management & Payments Dashboard"},
                {"id": "voice", "title": "Harbor Intake - AI Voice Agent, Admissions CRM & Lead Management SaaS"},
                {"id": "sales", "title": "AI Sales CRM | Automated Lead Scoring & Pipeline Assistant (AI Agent)"},
            ],
            "certificates": [],
        }
        certificates, projects, names = auto_highlights(job, payload)
        self.assertEqual(certificates, [])
        self.assertEqual(projects, ["finance", "voice", "sales", "trading"])
        self.assertEqual(len(names), 4)

    def test_fintech_highlights_prefer_diversity_when_available(self):
        payload = {
            "portfolio_projects": [
                {"id": "finance", "title": "FinTech SaaS Platform | Financial Management & Payments Dashboard"},
                {"id": "trading", "title": "FinTech Trading Platform | Real-Time Dashboard (Full-Stack)"},
                {"id": "voice", "title": "Harbor Intake - AI Voice Agent, Admissions CRM & Lead Management SaaS"},
                {"id": "sales", "title": "AI Sales CRM | Automated Lead Scoring & Pipeline Assistant (AI Agent)"},
                {"id": "legal", "title": "LetterDesk | AI Legal Letter Generator | Full-Stack Legal-Tech SaaS"},
            ],
        }
        _, projects, _ = auto_highlights({"title": "Banking payments platform"}, payload)
        self.assertEqual(projects, ["finance", "voice", "sales", "legal"])

    def test_trading_jobs_prioritize_trading_over_finance(self):
        payload = {
            "portfolio_projects": [
                {"id": "finance", "title": "FinTech SaaS Platform | Financial Management & Payments Dashboard"},
                {"id": "trading", "title": "FinTech Trading Platform | Real-Time Dashboard (Full-Stack)"},
                {"id": "voice", "title": "Harbor Intake - AI Voice Agent, Admissions CRM & Lead Management SaaS"},
                {"id": "sales", "title": "AI Sales CRM | Automated Lead Scoring & Pipeline Assistant (AI Agent)"},
                {"id": "legal", "title": "LetterDesk | AI Legal Letter Generator | Full-Stack Legal-Tech SaaS"},
            ],
        }
        _, projects, _ = auto_highlights({"title": "Fintech trading platform"}, payload)
        self.assertEqual(projects, ["trading", "voice", "sales", "legal"])

    def test_auto_highlights_fails_when_four_projects_are_not_available(self):
        job = {"title": "Voice AI Engineer"}
        payload = {
            "portfolio_projects": [
                {"id": "voice", "title": "Harbor Intake - AI Voice Agent, Admissions CRM & Lead Management SaaS"},
            ],
            "certificates": [],
        }
        with self.assertRaisesRegex(ValueError, "requires 4 portfolio projects"):
            auto_highlights(job, payload)

    def test_evaluation_payment_language_does_not_misclassify_legal_job_as_fintech(self):
        job = {
            "title": "Existing Legal SaaS MVP Review",
            "closest_proof": "Role access, organization isolation, and audit history",
            "reason": "Payment is verified",
        }
        payload = {
            "portfolio_projects": [
                {"id": "legal", "title": "LetterDesk | AI Legal Letter Generator | Full-Stack Legal-Tech SaaS"},
                {"id": "voice", "title": "Harbor Intake - AI Voice Agent, Admissions CRM & Lead Management SaaS"},
                {"id": "sales", "title": "AI Sales CRM | Automated Lead Scoring & Pipeline Assistant (AI Agent)"},
                {"id": "finance", "title": "FinTech SaaS Platform | Financial Management & Payments Dashboard"},
                {"id": "trading", "title": "FinTech Trading Platform | Real-Time Dashboard (Full-Stack)"},
            ],
            "certificates": [],
        }
        _, projects, names = auto_highlights(job, payload)
        self.assertEqual(projects, ["legal", "voice", "sales", "finance"])
        self.assertEqual(names[0], "LetterDesk | AI Legal Letter Generator | Full-Stack Legal-Tech SaaS")

    def test_slack_approval_is_bound_to_preview_user_and_channel(self):
        pending = {
            "preview_id": "preview-1",
            "slack_approval": {
                "token": "one-time-token",
                "user_id": "U123",
                "channel_id": "C123",
                "preview_id": "preview-1",
            },
        }
        args = SimpleNamespace(
            token="one-time-token", user_id="U123", channel_id="C123", preview_id="preview-1"
        )
        validate_slack_approval(pending, args)
        args.user_id = "U999"
        with self.assertRaisesRegex(ValueError, "user_id"):
            validate_slack_approval(pending, args)

    def test_stale_preview_is_rejected(self):
        now = dt.datetime(2026, 9, 11, 12, 15, tzinfo=dt.timezone.utc)
        pending = {
            "created_at": "2026-09-11T12:00:00Z",
            "preview_id": "p1",
            "job_id": "123",
            "job_title": "Test",
            "amount": 40,
            "cover_letter": "Hi",
            "upwork_preview": {"preview_id": "p1"},
        }
        with self.assertRaisesRegex(ValueError, "stale"):
            validate_pending(pending, now)

    def test_expired_upwork_preview_is_rejected_before_local_age_limit(self):
        now = dt.datetime(2026, 9, 11, 12, 16, tzinfo=dt.timezone.utc)
        pending = {
            "created_at": "2026-09-11T12:00:00Z",
            "preview_id": "p1",
            "job_id": "123",
            "job_title": "Test",
            "amount": 40,
            "cover_letter": "Hi",
            "upwork_preview": {
                "preview_id": "p1",
                "expires_at": "2026-09-11T12:15:00Z",
            },
        }
        with self.assertRaisesRegex(ValueError, "stale"):
            validate_pending(pending, now)

    def test_report_job_id_must_match(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text('{"qualified_jobs":[{"job_id":"123"}]}', encoding="utf-8")
            _, job = find_report("123", str(path))
            self.assertEqual(job["job_id"], "123")
            with self.assertRaisesRegex(ValueError, "No qualified"):
                find_report("999", str(path))


if __name__ == "__main__":
    unittest.main()
