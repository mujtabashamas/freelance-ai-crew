import unittest

from automations.upwork import run_sweep

CONFIG = {
    "excluded_client_countries": ["Pakistan", "India"],
    "minimum_hourly_rate_usd": 20,
    "minimum_fixed_budget_usd": 500,
    "maximum_client_invites": 0,
    "prefilter_max_proposals": 50,
    "prefilter_min_client_rating": 4.0,
}


def row(**overrides):
    job = {
        "id": "1",
        "title": "AI agent for patient intake",
        "description_snippet": "Build an AI agent in Python that books appointments.",
        "skills": ["AI Agent Development", "Python"],
        "job_type": "hourly",
        "budget": "$30.00–$50.00/hr",
        "proposals_tier": "5 to 10",
        "client": {"country": "United States", "verification_status": "VERIFIED", "rating": 4.9, "total_reviews": 12},
    }
    job.update(overrides)
    return job


class RowFilterTests(unittest.TestCase):
    def test_good_row_passes(self):
        self.assertIsNone(run_sweep.row_rejection(row(), CONFIG))

    def test_rejects_in_order_of_cheapest_proof(self):
        cases = {
            "already applied": row(applied=True),
            "excluded client country": row(client={"country": "IND", "verification_status": "VERIFIED"}),
            "payment not verified": row(client={"country": "United States", "verification_status": "NOT_VERIFIED"}),
            "hourly ceiling below the floor": row(budget="$8.00–$15.00/hr"),
            "fixed budget below the minimum": row(job_type="fixed", budget="$150.00"),
            "client rating below the minimum": row(client={"country": "United States", "verification_status": "VERIFIED", "rating": 3.5, "total_reviews": 5}),
            "not relevant to delivery": row(title="Logo design", description_snippet="Need a logo", skills=["Graphic Design"]),
        }
        for reason, job in cases.items():
            self.assertEqual(run_sweep.row_rejection(job, CONFIG), reason)

    def test_blocked_terms_match_whole_words_in_title_snippet_and_skills(self):
        self.assertEqual(run_sweep.row_rejection(row(skills=["n8n", "Python"]), CONFIG), "off-lane: n8n")
        self.assertEqual(run_sweep.row_rejection(row(title="AI trading bot in Python"), CONFIG), "off-lane: trading bot")
        self.assertEqual(run_sweep.row_rejection(row(description_snippet="Workflow in Make.com with AI"), CONFIG), "off-lane: make.com")
        # "ghl" must not match inside another word, and "make" alone is not blocked.
        self.assertIsNone(run_sweep.row_rejection(row(description_snippet="Make the AI agent highlight risks"), CONFIG))

    def test_proposal_tiers(self):
        self.assertIsNone(run_sweep.row_rejection(row(proposals_tier="20 to 50"), CONFIG))
        self.assertIsNone(run_sweep.row_rejection(row(proposals_tier="Less than 5"), CONFIG))
        self.assertIsNone(run_sweep.row_rejection(row(proposals_tier=None), CONFIG))
        # The cap is decided at the record stage, where the client's hiring record is known.
        self.assertIsNone(run_sweep.row_rejection(row(proposals_tier="50+"), CONFIG))

    def test_missing_budget_kept_unless_required(self):
        self.assertIsNone(run_sweep.row_rejection(row(budget=None), CONFIG))
        self.assertEqual(
            run_sweep.row_rejection(row(budget=None), {**CONFIG, "prefilter_require_budget": True}),
            "no posted budget",
        )

    def test_low_rating_needs_three_reviews(self):
        client = {"country": "United States", "verification_status": "VERIFIED", "rating": 3.0, "total_reviews": 1}
        self.assertIsNone(run_sweep.row_rejection(row(client=client), CONFIG))


def record(activity=None, **overrides):
    payload = {
        "can_apply": True,
        "data": {"marketplaceJobPosting": {"id": "1", "activityStat": {"jobActivity": activity or {}}}},
    }
    payload.update(overrides)
    return payload


class RecordFilterTests(unittest.TestCase):
    def test_clean_record_passes(self):
        self.assertIsNone(run_sweep.record_rejection(record(), CONFIG))

    def test_rejections(self):
        self.assertEqual(run_sweep.record_rejection(record(can_apply=False), CONFIG), "Upwork says not eligible to apply")
        short_on_connects = record(can_apply=False, connects_cost=19, connects_balance=12)
        self.assertIsNone(run_sweep.record_rejection(short_on_connects, CONFIG))
        self.assertEqual(run_sweep.record_rejection(record({"totalHired": 1}), CONFIG), "client already hired")
        self.assertEqual(run_sweep.record_rejection(record({"totalInvitedToInterview": 2}), CONFIG), "unproven client is already interviewing")
        self.assertEqual(run_sweep.record_rejection(record({"invitesSent": 3}), CONFIG), "client has sent invites")
        located = record(preferred_locations={"location_required": True, "countries": ["United States"]})
        self.assertEqual(run_sweep.record_rejection(located, CONFIG), "required location excludes Pakistan")
        open_location = record(preferred_locations={"location_required": True, "countries": ["Pakistan", "India"]})
        self.assertIsNone(run_sweep.record_rejection(open_location, CONFIG))


PROVEN = {"jobs_posted": 12, "jobs_with_hires": 9, "hire_rate_percent": 75}
LOW = {"jobs_posted": 12, "jobs_with_hires": 2, "hire_rate_percent": 17}
NEW = {"jobs_posted": 2, "jobs_with_hires": 1, "hire_rate_percent": 50}


def described(text, **overrides):
    payload = record(**overrides)
    payload["data"]["marketplaceJobPosting"]["content"] = {"description": text}
    return payload


class HiringRecordTests(unittest.TestCase):
    def test_hiring_class(self):
        self.assertEqual(run_sweep.client_hiring_class(record(client_record=PROVEN), CONFIG), "proven")
        self.assertEqual(run_sweep.client_hiring_class(record(client_record=LOW), CONFIG), "low")
        self.assertEqual(run_sweep.client_hiring_class(record(client_record=NEW), CONFIG), "new")
        self.assertEqual(run_sweep.client_hiring_class(record(), CONFIG), "unknown")
        at_line = {"jobs_posted": 5, "hire_rate_percent": 40}
        self.assertEqual(run_sweep.client_hiring_class(record(client_record=at_line), CONFIG), "proven")

    def test_low_hire_rate_is_dropped_whatever_the_activity(self):
        self.assertEqual(run_sweep.record_rejection(record(client_record=LOW), CONFIG), "client rarely hires")

    def test_proven_hirer_may_interview_invite_and_exceed_the_cap(self):
        busy = record({"totalInvitedToInterview": 4, "invitesSent": 6}, client_record=PROVEN)
        self.assertIsNone(run_sweep.record_rejection(busy, CONFIG, row(proposals_tier="50+")))
        self.assertEqual(
            run_sweep.record_rejection(record({"totalHired": 1}, client_record=PROVEN), CONFIG),
            "client already hired",
        )

    def test_new_client_invites_pass_but_interviews_and_the_cap_do_not(self):
        self.assertIsNone(run_sweep.record_rejection(record({"invitesSent": 5}, client_record=NEW), CONFIG))
        self.assertEqual(
            run_sweep.record_rejection(record({"totalInvitedToInterview": 1}, client_record=NEW), CONFIG),
            "unproven client is already interviewing",
        )
        self.assertEqual(
            run_sweep.record_rejection(record(client_record=NEW), CONFIG, row(proposals_tier="50+")),
            "over the proposal cap",
        )

    def test_one_invite_on_a_small_fixed_job_from_an_established_client(self):
        one_invite = record({"invitesSent": 1}, client_record=PROVEN)
        small_fixed = row(job_type="fixed", budget="600.00")
        self.assertEqual(run_sweep.record_rejection(one_invite, CONFIG, small_fixed), "one invite on a small fixed job")
        self.assertIsNone(run_sweep.record_rejection(one_invite, CONFIG, row(job_type="fixed", budget="4000.00")))
        self.assertIsNone(run_sweep.record_rejection(one_invite, CONFIG, row()))


class StatedPreferenceTests(unittest.TestCase):
    def test_country_and_agency_restrictions(self):
        for text in (
            "US only please.",
            "We are hiring US-based developers only.",
            "You must be based in the United States.",
            "Only candidates located in the UK will be considered.",
            "Agencies only, no solo freelancers.",
        ):
            self.assertIsNotNone(run_sweep.stated_preference(described(text)), text)
        agencies = record(preferred_qualifications={"contractor_type": "Agencies only"})
        self.assertEqual(run_sweep.stated_preference(agencies), "agency")
        self.assertEqual(run_sweep.record_rejection(described("UK only."), CONFIG), "states a preference: country")

    def test_ordinary_wording_is_not_a_restriction(self):
        for text in (
            "Please message us only through Upwork.",
            "We are a US-based company building an AI agent.",
            "Some overlap with UK working hours.",
            "Our customers are in Europe and Canada.",
        ):
            self.assertIsNone(run_sweep.stated_preference(described(text)), text)
        individuals = record(preferred_qualifications={"contractor_type": "Individuals only"})
        self.assertIsNone(run_sweep.stated_preference(individuals))


class ActiveWindowTests(unittest.TestCase):
    WINDOWS = {"active_windows": [["00:00", "03:00"], ["06:00", "21:00"]], "active_windows_timezone": "Asia/Karachi"}

    def at(self, hour, minute=0):
        import datetime as dt
        from zoneinfo import ZoneInfo
        return dt.datetime(2026, 11, 19, hour, minute, tzinfo=ZoneInfo("Asia/Karachi")).astimezone(dt.timezone.utc)

    def test_windows_in_local_time(self):
        inside = [self.at(0), self.at(2, 59), self.at(6), self.at(14), self.at(20, 59)]
        outside = [self.at(3), self.at(5, 59), self.at(21), self.at(23, 30)]
        for moment in inside:
            self.assertTrue(run_sweep.within_active_windows(self.WINDOWS, moment), moment)
        for moment in outside:
            self.assertFalse(run_sweep.within_active_windows(self.WINDOWS, moment), moment)

    def test_no_windows_means_always(self):
        self.assertTrue(run_sweep.within_active_windows({}, self.at(4)))


class RecordFetchTests(unittest.TestCase):
    def test_rate_limited_records_are_retried_and_missing_ones_returned_as_none(self):
        from unittest.mock import patch
        good = lambda job_id: {"data": {"marketplaceJobPosting": {"id": job_id}}}
        limited = {"status": "error", "error": "SENSITIVE_RATE_LIMIT_EXCEEDED"}
        answers = iter([[good("1"), limited, limited], [good("2"), limited], [limited]])
        rows = [{"id": "1"}, {"id": "2"}, {"id": "3"}]
        config = {"record_retry_wait_seconds": 0, "record_fetch_retries": 2}
        with patch.object(run_sweep, "run_upwork_batch", side_effect=lambda calls: next(answers)) as batch:
            records = run_sweep.fetch_full_records("org", rows, config)
        self.assertEqual(batch.call_count, 3)
        self.assertEqual([run_sweep.record_fetched(record) for record in records], [True, True, False])
        self.assertIsNone(records[2])


class AlertOnlyTests(unittest.TestCase):
    JOB = {
        "job_id": "1", "url": "https://www.upwork.com/jobs/~1", "title": "AI agent", "attack_class": "A",
        "total_score": 41, "budget_summary": "$3,000 fixed", "proposal_count": 55, "interviews": 2,
        "connects_cost": 16, "client_country": "United Kingdom", "client_total_spend_usd": 40000,
        "client_jobs_with_hires": 9, "client_relevant_posting_evidence": "none", "buyer_evaluation": "ok",
        "recommended_bid": "$2,600", "pricing_rationale": "13% under", "reason": "fit", "closest_proof": "x",
        "contract_type": "fixed", "published_at": "2026-11-19T10:00:00Z",
    }

    def test_alert_only_card_has_no_proposal_button_and_shows_the_hiring_record(self):
        import datetime as dt
        import json
        job = dict(self.JOB)
        snapshot = {"full_job_records": [record(client_record=PROVEN)]}
        now = dt.datetime(2026, 11, 19, 10, 30, tzinfo=dt.timezone.utc)
        run_sweep.enrich_client_evidence({"qualified_jobs": [job]}, snapshot, CONFIG, now)
        blocks = run_sweep.format_slack_blocks(job, alerts_only=True)
        text = json.dumps(blocks)
        self.assertNotIn("proposal_prepare", text)
        self.assertIn("Proven hirer: 75% hire rate over 12 posts", text)
        self.assertIn("Boost is worth it", text)
        self.assertIn("proposal_prepare", json.dumps(run_sweep.format_slack_blocks(job)))
        late = now + dt.timedelta(hours=3)
        run_sweep.enrich_client_evidence({"qualified_jobs": [job]}, snapshot, CONFIG, late)
        self.assertIn("No boost", job["boost_advice"])

    def test_proven_hirer_activity_does_not_hold_the_job(self):
        snapshot = {"full_job_records": [record(client_record=PROVEN)]}
        self.assertEqual(run_sweep.activity_hold_reasons(self.JOB | {"invites": 3}, CONFIG, snapshot), [])
        self.assertEqual(len(run_sweep.activity_hold_reasons(self.JOB | {"invites": 3}, CONFIG, None)), 2)
        new = {"full_job_records": [record(client_record=NEW)]}
        self.assertEqual(
            run_sweep.activity_hold_reasons(self.JOB | {"invites": 3, "interviews": 0}, CONFIG, new), [])

    def test_word_cap(self):
        body = "Hi,\n\n" + ("Pipeline CRM handled this well. " * 70) + "Which part worries you?\n\nBest,\nAlex"
        with self.assertRaisesRegex(ValueError, "60 to 250 words"):
            run_sweep.validate_proposal_copy({"job_id": "1", "proposal": body})


if __name__ == "__main__":
    unittest.main()


class EarlyAlertTests(unittest.TestCase):
    def snapshot(self):
        rows = [
            row(id="1", url="https://www.upwork.com/jobs/~1", published_date="2026-11-16T10:00:00Z"),
            row(id="2", url="https://www.upwork.com/jobs/~2", published_date="2026-11-16T10:20:00Z"),
        ]
        records = [
            {"connects_cost": 15, "data": {"marketplaceJobPosting": {"id": "1", "activityStat": {"jobActivity": {"invitesSent": 0, "totalInvitedToInterview": 0}}}}},
        ]
        return {"search_results": rows, "full_job_records": records}

    def test_newest_first_and_skips_already_announced(self):
        jobs = run_sweep.early_alert_jobs(self.snapshot(), {}, {})
        self.assertEqual([job["id"] for job in jobs], ["2", "1"])
        jobs = run_sweep.early_alert_jobs(self.snapshot(), {"notified_early_job_ids": ["2"]}, {})
        self.assertEqual([job["id"] for job in jobs], ["1"])
        self.assertEqual(run_sweep.early_alert_jobs(self.snapshot(), {}, {"early_alerts": False}), [])
        self.assertEqual(len(run_sweep.early_alert_jobs(self.snapshot(), {}, {"maximum_early_alerts_per_run": 1})), 1)

    def test_message_says_unscored_and_carries_the_facts(self):
        import datetime as dt
        job = run_sweep.early_alert_jobs(self.snapshot(), {}, {})[1]
        now = dt.datetime(2026, 11, 16, 10, 25, tzinfo=dt.timezone.utc)
        text = run_sweep.format_early_message(job, now)
        self.assertIn("not scored yet", text)
        self.assertIn("25 min ago", text)
        self.assertIn("5 to 10 proposals", text)
        self.assertIn("15 Connects", text)
        self.assertIn("Invites 0 | Interviewing 0", text)

    def test_send_records_ids_and_survives_a_slack_failure(self):
        from unittest.mock import patch
        import datetime as dt
        state = {}
        calls = []

        def fake_post(token, channel, text, blocks=None):
            calls.append(text)
            if len(calls) == 1:
                raise RuntimeError("slack down")

        now = dt.datetime(2026, 11, 16, 10, 25, tzinfo=dt.timezone.utc)
        with patch.object(run_sweep, "post_to_slack_bot", fake_post), patch.object(run_sweep, "write_json_atomic") as write:
            sent = run_sweep.send_early_alerts(self.snapshot(), state, {}, now, ("token", "channel"), None)
        self.assertEqual(sent, ["1"])
        self.assertEqual(state["notified_early_job_ids"], ["1"])
        write.assert_called_once()


class BudgetWithoutDollarSignTests(unittest.TestCase):
    """Live rows give budgets as '5.00–6.00/hr' and '300.00', with no dollar sign."""

    def test_amounts_parse_without_dollar_sign(self):
        self.assertEqual(run_sweep.dollar_amounts("5.00–6.00/hr"), [5.0, 6.0])
        self.assertEqual(run_sweep.dollar_amounts("300.00"), [300.0])
        self.assertEqual(run_sweep.dollar_amounts("$1,500.00"), [1500.0])


class QuickJobTests(unittest.TestCase):
    """Owner decision, 2026-11-23: small fixed jobs for fast reviews, from clients who rate well."""

    QUICK = {**CONFIG, "minimum_fixed_budget_usd": 100, "quick_job_fixed_usd": 500,
             "quick_job_max_proposals": 20, "minimum_client_feedback_given": 4.5,
             "client_feedback_minimum_samples": 3}

    def small(self, **overrides):
        return row(job_type="fixed", budget="$250.00", **overrides)

    def test_small_fixed_job_passes_the_row_stage_at_the_lower_floor(self):
        self.assertIsNone(run_sweep.row_rejection(self.small(), self.QUICK))
        self.assertEqual(run_sweep.row_rejection(row(job_type="fixed", budget="$60.00"), self.QUICK),
                         "fixed budget below the minimum")

    def test_small_fixed_job_needs_a_proven_hirer_and_a_small_pool(self):
        self.assertIsNone(run_sweep.record_rejection(record(client_record=PROVEN), self.QUICK, self.small()))
        self.assertEqual(run_sweep.record_rejection(record(client_record=NEW), self.QUICK, self.small()),
                         "small fixed job from an unproven client")
        self.assertEqual(
            run_sweep.record_rejection(record(client_record=PROVEN), self.QUICK, self.small(proposals_tier="20 to 50")),
            None)
        self.assertEqual(
            run_sweep.record_rejection(record(client_record=PROVEN), self.QUICK, self.small(proposals_tier="50+")),
            "small fixed job is already crowded")

    def test_larger_fixed_job_keeps_the_proven_hirer_exception(self):
        big = row(job_type="fixed", budget="$2,000.00", proposals_tier="50+")
        self.assertIsNone(run_sweep.record_rejection(record(client_record=PROVEN), self.QUICK, big))

    def test_client_who_rates_freelancers_low_is_dropped(self):
        harsh = record(client_record=PROVEN)
        harsh["client_work_history"] = {"closed": [{"feedback_score": 5}, {"feedback_score": 3}, {"feedback_score": 4}]}
        self.assertEqual(run_sweep.record_rejection(harsh, self.QUICK), "client leaves low feedback")
        fair = record(client_record=PROVEN)
        fair["client_work_history"] = {"closed": [{"feedback_score": 5}, {"feedback_score": 5}, {"feedback_score": 1},
                                                  {"feedback_score": 5}, {"feedback_score": 5}, {"feedback_score": 5},
                                                  {"feedback_score": 5}, {"feedback_score": 5}, {"feedback_score": 5}]}
        self.assertIsNone(run_sweep.record_rejection(fair, self.QUICK))
        thin = record(client_record=PROVEN)
        thin["client_work_history"] = {"closed": [{"feedback_score": 2}, {"feedback_to_client_score": 5}]}
        self.assertIsNone(run_sweep.record_rejection(thin, self.QUICK))


class BudgetGateTests(unittest.TestCase):
    """Owner decision, 2026-11-23: price never gates a job; the score decides."""

    OFF = {**CONFIG, "budget_gates": False}

    def test_low_and_missing_budgets_pass_when_gates_are_off(self):
        self.assertIsNone(run_sweep.row_rejection(row(budget="$8.00–$15.00/hr"), self.OFF))
        self.assertIsNone(run_sweep.row_rejection(row(job_type="fixed", budget="$40.00"), self.OFF))
        self.assertIsNone(run_sweep.row_rejection(row(budget=None), self.OFF))
        for job in ({"contract_type": "Hourly", "budget_summary": "$8-$15/hour"},
                    {"contract_type": "Fixed", "budget_summary": "$40 fixed"},
                    {"contract_type": "Hourly", "budget_summary": "not stated"}):
            self.assertTrue(run_sweep.posted_budget_meets_minimum(job, self.OFF))

    def test_gates_stay_on_by_default(self):
        self.assertEqual(run_sweep.row_rejection(row(budget="$8.00–$15.00/hr"), CONFIG),
                         "hourly ceiling below the floor")
        self.assertFalse(run_sweep.posted_budget_meets_minimum(
            {"contract_type": "Fixed", "budget_summary": "$40 fixed"}, CONFIG))

    def test_small_fixed_job_still_needs_a_proven_hirer(self):
        cheap = row(job_type="fixed", budget="$40.00")
        self.assertEqual(run_sweep.record_rejection(record(client_record=NEW), self.OFF, cheap),
                         "small fixed job from an unproven client")
        self.assertIsNone(run_sweep.record_rejection(record(client_record=PROVEN), self.OFF, cheap))
