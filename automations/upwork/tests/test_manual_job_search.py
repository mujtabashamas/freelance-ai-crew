import unittest

from automations.upwork.manual_job_search import build_request, format_job, parse_result


class ManualJobSearchTests(unittest.TestCase):
    def test_builds_single_recency_sorted_query_with_user_configured_payment_filter(self):
        request = build_request('("AI agent" OR MCP)', "org-123", 7)
        self.assertEqual(len(request["calls"]), 1)
        call = request["calls"][0]
        self.assertEqual(call["name"], "upwork__find_jobs")
        self.assertEqual(call["arguments"]["action"], "search")
        self.assertEqual(call["arguments"]["params"], {
            "query": '("AI agent" OR MCP)',
            "sort": "recency",
            "verified_payment_only": True,
            "limit": 7,
        })

    def test_parses_structured_mcp_result(self):
        value = {"jobs": [{"id": "job-1"}]}
        self.assertEqual(parse_result({"results": [{"structuredContent": value}]}), value)

    def test_formats_result_without_scoring_or_recommendation(self):
        text = format_job({
            "id": "job-1",
            "title": "AI workflow",
            "url": "https://www.upwork.com/jobs/job-1",
            "description_snippet": "Build an integration",
            "client": {"country": "United States"},
        }, 1)
        self.assertIn("AI workflow", text)
        self.assertIn("Build an integration", text)
        self.assertNotIn("score", text.casefold())
        self.assertNotIn("apply", text.casefold())


if __name__ == "__main__":
    unittest.main()
