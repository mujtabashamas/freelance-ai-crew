import json
import subprocess
import unittest
from unittest.mock import patch

from automations.upwork import run_sweep


class ClaudeEvaluatorTests(unittest.TestCase):
    def test_command_is_read_only_structured_and_mcp_free(self):
        with patch.object(run_sweep, "find_claude", return_value="/usr/bin/claude"):
            command = run_sweep.evaluator_command({"claude_model": "claude-opus-5-5", "evaluator_max_budget_usd": 15})
        self.assertEqual(command[:2], ["/usr/bin/claude", "-p"])
        self.assertEqual(command[command.index("--allowedTools") + 1], "Read,Grep,Glob")
        self.assertEqual(command[command.index("--permission-mode") + 1], "dontAsk")
        self.assertIn("--strict-mcp-config", command)
        self.assertIn("--no-session-persistence", command)
        self.assertEqual(command[command.index("--output-format") + 1], "json")
        json.loads(command[command.index("--json-schema") + 1])
        self.assertEqual(command[command.index("--max-budget-usd") + 1], "15")

    def run_with_stdout(self, stdout, returncode=0):
        completed = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")
        with patch.object(run_sweep, "find_claude", return_value="/usr/bin/claude"), \
                patch.object(run_sweep.subprocess, "run", return_value=completed):
            return run_sweep.run_evaluator({}, "prompt")

    def test_returns_structured_output(self):
        report = {"qualified_jobs": [], "review_jobs": []}
        envelope = {"is_error": False, "structured_output": report, "num_turns": 3, "total_cost_usd": 1.2}
        self.assertEqual(self.run_with_stdout(json.dumps(envelope)), report)

    def test_raises_on_error_envelope_or_missing_report(self):
        with self.assertRaisesRegex(RuntimeError, "Claude evaluation failed"):
            self.run_with_stdout(json.dumps({"is_error": True, "result": "budget exceeded"}))
        with self.assertRaisesRegex(RuntimeError, "no structured report"):
            self.run_with_stdout(json.dumps({"is_error": False, "result": "text only"}))
        with self.assertRaisesRegex(RuntimeError, "exit code 1"):
            self.run_with_stdout("", returncode=1)


if __name__ == "__main__":
    unittest.main()
