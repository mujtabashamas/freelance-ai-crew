import contextlib
import datetime as dt
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "tools/program.py"
SPEC = importlib.util.spec_from_file_location("upwork_research_program", SOURCE)
program = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(program)


class ProgramTests(unittest.TestCase):
    def run_cli(self, path, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = program.main(["--data", str(path), *args])
        self.assertEqual(result, 0)
        return output.getvalue()

    def test_records_manual_search_and_personal_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.json"
            self.run_cli(path, "record-search", "--date", "2026-09-25", "--lane", "rescue",
                         "--results", "12", "--relevant", "4", "--viable", "1")
            self.run_cli(path, "record-proposal", "--id", "local-1", "--date", "2026-09-25",
                         "--lane", "rescue", "--variant", "outcome-led", "--connects", "20")
            self.run_cli(path, "record-outcome", "--id", "local-1", "--viewed", "yes",
                         "--replied", "no")
            state = program.read_state(path)
            text = program.report(state, "2026-09", dt.date(2026, 9, 28))
            self.assertIn("rescue: 1 checks, 12 results, 4 relevant, 1 viable", text)
            self.assertIn("Personally viewed: 1/1 known (0 unknown)", text)
            self.assertIn("Personally hired: 0/0 known (1 unknown)", text)
            self.assertNotIn("local-1\n", text.split("Outcome checks due")[1])

    def test_does_not_count_unknown_as_no_or_invent_profile_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.json"
            self.run_cli(path, "record-proposal", "--id", "local-2", "--date", "2026-09-25",
                         "--lane", "documents", "--variant", "current", "--connects", "18")
            self.run_cli(path, "record-profile", "--date", "2026-09-25", "--version", "baseline",
                         "--views", "4", "--invites", "1")
            text = program.report(program.read_state(path), "2026-09", dt.date(2026, 9, 28))
            self.assertIn("Personally viewed: 0/0 known (1 unknown)", text)
            self.assertIn("Outcome checks due (2+ calendar days, still unknown): local-2", text)
            self.assertIn("boosted impressions unknown, clicks unknown", text)

    def test_invalid_search_counts_and_duplicate_id_do_not_change_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.json"
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    program.main(["--data", str(path), "record-search", "--date", "2026-09-25",
                                  "--lane", "handoff", "--results", "1", "--relevant", "2", "--viable", "1"])
            self.assertFalse(path.exists())
            self.run_cli(path, "record-proposal", "--id", "same", "--date", "2026-09-25",
                         "--lane", "handoff", "--variant", "current", "--connects", "20")
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    program.main(["--data", str(path), "record-proposal", "--id", "same",
                                  "--date", "2026-09-25", "--lane", "handoff",
                                  "--variant", "current", "--connects", "20"])
            self.assertEqual(len(program.read_state(path)["proposals"]), 1)


if __name__ == "__main__":
    unittest.main()
