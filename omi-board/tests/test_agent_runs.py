"""Agent runs: one row per agent session run, with token and cost totals per item and overall."""
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json


class AgentRuns(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "task", "A"); run_cli(self.root, "add", "task", "B")

    def tearDown(self):
        self._tmp.cleanup()

    def test_runs_and_totals(self):
        # Catches: totals summed across items, or float noise in cost (0.05 + 0.02).
        run_cli_json(self.root, "agent-run", "add", "OMI-1", "--slot", "eng-1", "--profile", "claudecode",
                     "--harness", "claude", "--model", "sonnet", "--effort", "medium", "--session", "s-1",
                     "--input-tokens", "10", "--output-tokens", "3", "--cost", "0.05", "--duration-ms", "1200",
                     "--outcome", "done")
        run_cli(self.root, "agent-run", "add", "OMI-1", "--input-tokens", "5", "--cost", "0.02")
        run_cli(self.root, "agent-run", "add", "OMI-2", "--input-tokens", "7", "--cost", "1")
        one = run_cli_json(self.root, "agent-run", "list", "OMI-1")
        self.assertEqual(len(one["runs"]), 2)
        self.assertEqual((one["totals"]["runs"], one["totals"]["cost_usd"], one["totals"]["input_tokens"],
                          one["totals"]["output_tokens"]), (2, 0.07, 15, 3))
        first = one["runs"][0]
        self.assertEqual((first["key"], first["slot"], first["session"], first["model"], first["outcome"]),
                         ("OMI-1", "eng-1", "s-1", "sonnet", "done"))
        self.assertEqual(run_cli_json(self.root, "agent-run", "list")["totals"]["runs"], 3)

    def test_bad_number_and_unknown_item_exit_1(self):
        self.assertEqual(run_cli(self.root, "agent-run", "add", "OMI-1", "--input-tokens", "many")[0], 1)
        self.assertEqual(run_cli(self.root, "agent-run", "add", "OMI-9")[0], 1)


if __name__ == "__main__":
    unittest.main()
