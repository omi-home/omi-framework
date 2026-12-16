"""list_runs/totals via the use cases (the CLI-driven cases live in e2e; pricing in test_record_run)."""
import tempfile
import unittest

from helpers import make_root
from omi_board.entry.wiring import items_ports, runs_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.runs.use_cases.list_runs import list_runs, totals
from omi_board.runs.use_cases.record_run import add_run
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


class ListRuns(unittest.TestCase):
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

    def test_list_runs_and_totals_per_item_and_board(self):
        # Catches: totals summed across items, or float noise in cost (0.05 + 0.02).
        with transaction(self.conn):
            add_run(self.p, "OMI-1", slot="eng-1", profile="claudecode", harness="claude", model="sonnet",
                    effort="medium", harness_session="s-1", input_tokens=10, output_tokens=3,
                    cost_usd=0.05, duration_ms=1200, outcome="done")
            add_run(self.p, "OMI-1", input_tokens=5, cost_usd=0.02)
            add_run(self.p, "OMI-2", input_tokens=7, cost_usd=1)
        one = list_runs(self.p, "OMI-1")
        totals_one = totals(self.p, "OMI-1")
        self.assertEqual(len(one), 2)
        self.assertEqual((totals_one["runs"], totals_one["cost_usd"], totals_one["input_tokens"],
                          totals_one["output_tokens"]), (2, 0.07, 15, 3))
        first = one[0]
        self.assertEqual((first["key"], first["slot"], first["session"], first["model"], first["outcome"]),
                         ("OMI-1", "eng-1", "s-1", "sonnet", "done"))
        self.assertEqual(totals(self.p, None)["runs"], 3)


if __name__ == "__main__":
    unittest.main()
