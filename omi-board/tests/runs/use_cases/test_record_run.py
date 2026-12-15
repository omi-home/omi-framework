"""record_run pricing and finish behaviour (moved from AgentRunPricing; the CLI-driven cases live in e2e)."""
import tempfile
import unittest

from helpers import make_root
from omi_board import squad_config as sc
from omi_board.entry.wiring import items_ports, runs_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.runs.use_cases.list_runs import list_runs
from omi_board.runs.use_cases.record_run import finish_run, start_run
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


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
            run = start_run(runs_ports(self.conn), self.key, account="oa")
            finish_run(runs_ports(self.conn), self.key, run, input_tokens=1000, output_tokens=500,
                       cache_read_tokens=2000, cache_creation_tokens=0, outcome="done", **fields)
        return list_runs(runs_ports(self.conn), self.key)[0]["cost_usd"]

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
            run = start_run(runs_ports(self.conn), self.key, account="oa")
            finish_run(runs_ports(self.conn), self.key, run, outcome="done")
        self.assertIsNone(list_runs(runs_ports(self.conn), self.key)[0]["cost_usd"])


if __name__ == "__main__":
    unittest.main()
