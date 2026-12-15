"""record_run pricing and finish behaviour (moved from AgentRunPricing; the CLI-driven cases live in e2e)."""
import tempfile
import unittest

from helpers import make_root
from omi_board import squad_config as sc
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.entry.wiring import accounts_ports, items_ports, runs_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.runs.use_cases.list_runs import list_runs
from omi_board.runs.use_cases.record_run import add_run, finish_run, start_run
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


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
            add_account_case(accounts_ports(self.conn), "oa", "api", "t", protocol="openai-chat", base_url="https://x",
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
            add_account_case(accounts_ports(self.conn), "oa", "api", "t", protocol="openai-chat", base_url="https://x",
                           secret="sk-abc12345", prices={"input": 1.0, "output": 2.0, "cache_read": 0.5, "cache_write": 0})
            run = start_run(runs_ports(self.conn), self.key, account="oa")
            finish_run(runs_ports(self.conn), self.key, run, outcome="done")
        self.assertIsNone(list_runs(runs_ports(self.conn), self.key)[0]["cost_usd"])


class RecordRun(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_item(items_ports(self.conn), "OMI", "task", "A")
            add_item(items_ports(self.conn), "OMI", "task", "B")
        self.p = runs_ports(self.conn)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_start_then_finish_fills_one_row(self):
        # Catches: finish_run inserting a second row, or overwriting fields it was not given.
        with transaction(self.conn):
            r = start_run(self.p, "OMI-1", slot="eng-1", model="opus", effort="high")
            rows = list_runs(self.p, "OMI-1")
            self.assertEqual((len(rows), rows[0]["outcome"], rows[0]["model"]), (1, "running", "opus"))
            finish_run(self.p, "OMI-1", r, cost_usd=0.4, outcome="ok", harness_session="s1")
            rows = list_runs(self.p, "OMI-1")
            self.assertEqual((len(rows), rows[0]["cost_usd"], rows[0]["outcome"], rows[0]["model"], rows[0]["session"]),
                             (1, 0.4, "ok", "opus", "s1"))

    def test_finish_run_of_other_item_refused(self):
        with transaction(self.conn):
            r = start_run(self.p, "OMI-2")
            with self.assertRaises(BoardError) as caught:
                finish_run(self.p, "OMI-1", r, outcome="ok")
            self.assertIn("is not a run of", str(caught.exception))

    def test_add_unknown_field_rejected(self):
        with transaction(self.conn):
            with self.assertRaises(ValueError):
                add_run(self.p, "OMI-1", bogus=1)


if __name__ == "__main__":
    unittest.main()
