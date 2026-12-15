"""Agent runs: one row per agent session run, with token and cost totals per item and overall."""
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json
from omi_board import squad_config as sc
from omi_board.agent_runs import finish_run, list_runs, start_run
from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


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

    def test_start_then_add_fills_one_row(self):
        # Catches: add --run inserting a second row, or overwriting fields it was not given.
        r = run_cli_json(self.root, "agent-run", "start", "OMI-1", "--slot", "eng-1", "--model", "opus",
                         "--effort", "high")["run"]
        rows = run_cli_json(self.root, "agent-run", "list", "OMI-1")["runs"]
        self.assertEqual((len(rows), rows[0]["outcome"], rows[0]["model"]), (1, "running", "opus"))
        out = run_cli_json(self.root, "agent-run", "add", "OMI-1", "--run", str(r), "--cost", "0.4",
                           "--outcome", "ok", "--session", "s1")
        self.assertEqual(out, {"key": "OMI-1", "run": r})
        rows = run_cli_json(self.root, "agent-run", "list", "OMI-1")["runs"]
        self.assertEqual((len(rows), rows[0]["cost_usd"], rows[0]["outcome"], rows[0]["model"], rows[0]["session"]),
                         (1, 0.4, "ok", "opus", "s1"))

    def test_add_without_run_inserts(self):
        run_cli(self.root, "agent-run", "add", "OMI-1", "--cost", "1")
        run_cli(self.root, "agent-run", "add", "OMI-1", "--cost", "2")
        self.assertEqual(len(run_cli_json(self.root, "agent-run", "list", "OMI-1")["runs"]), 2)

    def test_add_run_of_other_item_refused(self):
        r = run_cli_json(self.root, "agent-run", "start", "OMI-2")["run"]
        code, _, err = run_cli(self.root, "agent-run", "add", "OMI-1", "--run", str(r), "--outcome", "ok")
        self.assertEqual(code, 1)
        self.assertIn("is not a run of", err)

    def test_finish_run_records_skills(self):
        # Catches: skills stored as text the squad cannot read back, or a non-object accepted.
        r = run_cli_json(self.root, "agent-run", "start", "OMI-1", "--slot", "eng-1")["run"]
        self.assertIsNone(run_cli_json(self.root, "agent-run", "list", "OMI-1")["runs"][0]["skills"])
        run_cli_json(self.root, "agent-run", "add", "OMI-1", "--run", str(r), "--outcome", "ok",
                     "--skills", '{"omi-skills:execute": 2}')
        self.assertEqual(run_cli_json(self.root, "agent-run", "list", "OMI-1")["runs"][0]["skills"],
                         {"omi-skills:execute": 2})
        for bad in ("[1]", "{not json", '{"x": "two"}'):
            code, _, err = run_cli(self.root, "agent-run", "add", "OMI-1", "--run", str(r), "--skills", bad)
            self.assertEqual(code, 1, bad)
            self.assertIn("--skills", err)


class AgentRunPricing(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            self.key = add_item(items_ports(self.conn), "OMI", "task", "A")

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _run(self, prices, **fields):
        with transaction(self.conn):
            sc.add_account(self.conn, "oa", "api", "t", protocol="openai-chat", base_url="https://x",
                           secret="sk-abc12345", prices=prices)
            run = start_run(self.conn, self.key, account="oa")
            finish_run(self.conn, self.key, run, input_tokens=1000, output_tokens=500, cache_read_tokens=2000,
                       cache_creation_tokens=0, outcome="done", **fields)
        return list_runs(self.conn, self.key)[0]["cost_usd"]

    def test_cost_priced_from_account(self):
        cost = self._run({"input": 1.0, "output": 2.0, "cache_read": 0.5, "cache_write": 0})
        self.assertAlmostEqual(cost, 0.003)

    def test_cost_reported_kept(self):
        self.assertEqual(self._run({"input": 1.0, "output": 2.0}, cost_usd=0.42), 0.42)

    def test_cost_not_priced_without_prices(self):
        self.assertIsNone(self._run(None))

    def test_no_tokens_stays_unpriced(self):
        # Catches: a run with no token counts priced at 0 although its account has prices.
        with transaction(self.conn):
            sc.add_account(self.conn, "oa", "api", "t", protocol="openai-chat", base_url="https://x",
                           secret="sk-abc12345", prices={"input": 1.0, "output": 2.0, "cache_read": 0.5, "cache_write": 0})
            run = start_run(self.conn, self.key, account="oa")
            finish_run(self.conn, self.key, run, outcome="done")
        self.assertIsNone(list_runs(self.conn, self.key)[0]["cost_usd"])


if __name__ == "__main__":
    unittest.main()
