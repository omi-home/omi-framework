"""SqliteRuns adapter: the adapter methods the runs use cases call, exercised directly."""
import tempfile
import unittest

from helpers import make_root
from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.runs.adapters.sqlite_runs import SqliteRuns
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


class SqliteRunsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_item(items_ports(self.conn), "OMI", "task", "A")
            add_item(items_ports(self.conn), "OMI", "task", "B")
        self.repo = SqliteRuns(self.conn)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_insert_run_and_read_back(self):
        with transaction(self.conn):
            item_id = items_ports(self.conn).items.get_item("OMI-1")["id"]
            run_id = self.repo.insert_run(item_id, slot="eng-1", input_tokens=10, cost_usd=0.05)
            self.assertEqual(run_id, 1)
            rows = self.repo.runs_for(item_id)
            self.assertEqual([(r["key"], r["slot"], r["input_tokens"]) for r in rows], [("OMI-1", "eng-1", 10)])
            row = self.repo.run(run_id)
            self.assertEqual(row["cost_usd"], 0.05)
            other_id = items_ports(self.conn).items.get_item("OMI-2")["id"]
            self.assertIsNone(self.repo.run_of(run_id, other_id))
            self.assertEqual(self.repo.run_of(run_id, item_id)[0], 1)
            self.assertEqual(self.repo.totals_row(item_id)[0], 1)
            self.assertEqual(self.repo.totals_row(None)[0], 1)

    def test_account_prices(self):
        with transaction(self.conn):
            self.conn.execute("INSERT INTO accounts(name, kind, protocol, secret, price_input, price_output,"
                              " price_cache_read, price_cache_write) VALUES ('oa','api','openai-chat','t', 1, 2, .5, 0)")
            prices = self.repo.account_prices("oa")
            self.assertEqual((prices["price_input"], prices["price_output"], prices["price_cache_read"], prices["price_cache_write"]),
                             (1.0, 2.0, 0.5, 0.0))
            self.assertIsNone(self.repo.account_prices("nope"))

    def test_rename_account_and_run_counts(self):
        with transaction(self.conn):
            item_id = items_ports(self.conn).items.get_item("OMI-1")["id"]
            run_id = self.repo.insert_run(item_id, account="A", outcome="running")
            self.repo.rename_account("B", "A")   # (new_name, name)
            self.assertEqual(self.repo.run(run_id)["account"], "B")
            # the squad_config pick reads (_counts_by_account / last_run_by_account) stay on the flat module until Task 10.
            self.assertEqual(self.repo.running_counts()["B"], 1)
            self.assertIn("B", self.repo.last_run_by_account())


if __name__ == "__main__":
    unittest.main()
