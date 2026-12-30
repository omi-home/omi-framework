"""omi_board.quota.use_cases.current: the current windows of an account and what the squad used in them."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.entry.wiring import accounts_ports, items_ports, quota_ports, runs_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.quota.adapters.sqlite_quota import SqliteQuota
from omi_board.quota.use_cases.current import current
from omi_board.quota.use_cases.record import record
from omi_board.runs.use_cases.record_run import add_run
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]
NOW = "2026-12-07T10:00:00Z"
SECRET = "tok-A-secret-0000"


class Current(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)
        self.do(add_account_case, "A", "subscription", "t", secret=SECRET, models=["sonnet"])
        self.do(add_account_case, "B", "subscription", "t", secret="tok-B-secret-0000", models=["sonnet"])

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        ports = runs_ports(self.conn) if fn is add_run else quota_ports(self.conn) if fn is record else accounts_ports(self.conn) if fn in (add_account_case, edit_account_case, rest_account_case) else self.conn
        with transaction(self.conn):
            return fn(ports, *args, **kwargs)

    def test_current_ignores_passed_reset(self):
        # Catches: a window that already reset still shown (or used for the threshold) as current.
        self.do(record, "A", EVENT, "squad", NOW)
        cur = current(quota_ports(self.conn), "A", "2026-12-07T14:00:00Z")   # after the 5h reset
        self.assertIsNone(cur["five_hour"])
        self.assertEqual(cur["seven_day"]["utilization"], 0.7)
        self.assertEqual(cur["observed_at"], "2026-12-07T10:00:00.000Z")
        self.assertEqual(current(quota_ports(self.conn), "B", NOW)["five_hour"], None)

    def test_current_source_is_newest_sample(self):
        # Catches: the source taken from the live window's sample, so a read newer than the run still says "run".
        self.do(record, "A", EVENT, "squad", NOW)
        account_id = accounts_ports(self.conn).accounts.account( "A")["id"]
        self.do(lambda conn, *args: SqliteQuota(conn).store_samples(*args), account_id,
                [{"window": "five_hour", "utilization": 0.5, "resets_at": None, "status": "allowed"}],
                "2026-12-07T10:05:00.000Z", "read")
        cur = current(quota_ports(self.conn), "A", "2026-12-07T10:06:00Z")
        self.assertEqual(cur["five_hour"]["source"], "run")
        self.assertEqual(cur["source"], "read")
        self.assertEqual(cur["observed_at"], "2026-12-07T10:05:00.000Z")

    def test_current_squad_sums_only_this_account_in_window(self):
        # Catches: other accounts' runs, or runs before the window started, counted as this window's usage.
        self.do(record, "A", EVENT, "squad", NOW)
        key = self.do(lambda conn, *args: add_item(items_ports(conn), *args), "OMI", "chore", "x")
        runs = [("A", "2026-12-07T09:00:00.000Z", 100, 0.5),    # inside 5h (since 08:00) and 7d
                ("A", "2026-12-07T07:00:00.000Z", 10, 0.25),    # inside 7d only
                ("A", "2026-11-30T00:00:00.000Z", 1, 1.0),      # before the 7d window (since 12-06 05:00)
                ("B", "2026-12-07T09:30:00.000Z", 1000, 9.0)]   # another account
        for account, at, tokens, cost in runs:
            run_id = self.do(add_run, key, account=account, input_tokens=tokens, output_tokens=tokens,
                             cache_read_tokens=0, cache_creation_tokens=0, cost_usd=cost)
            self.conn.execute("UPDATE agent_runs SET created_at=? WHERE id=?", (at, run_id))
        squad = current(quota_ports(self.conn), "A", NOW)["squad"]
        self.assertEqual(squad, {"five_hour": {"tokens": 200, "cost": 0.5},
                                 "seven_day": {"tokens": 220, "cost": 0.75},
                                 "hourly": None, "weekly": None, "monthly": None})


if __name__ == "__main__":
    unittest.main()
