"""omi_board.quota.use_cases.record: usage samples from a run's event lines, rests on a hit limit."""
import json
import tempfile
import unittest
from pathlib import Path

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.entry.wiring import accounts_ports, quota_ports, settings_ports
from omi_board.settings.use_cases.show import show
from omi_board.quota.use_cases.record import record
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]
NOW = "2026-12-07T10:00:00Z"
FIVE_RESET = "2026-12-07T13:00:00.000Z"    # 1796648400
SEVEN_RESET = "2026-12-13T05:00:00.000Z"   # 1797138000
SECRET = "tok-A-secret-0000"


def event(five_status="allowed", five=0.2, seven=0.7):
    data = json.loads(EVENT)
    windows = data["rate_limit_info"]["unifiedWindows"]
    windows["five_hour"].update(status=five_status, utilization=five)
    windows["seven_day"]["utilization"] = seven
    return json.dumps(data)


class Record(unittest.TestCase):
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
        ports = quota_ports(self.conn) if fn is record else accounts_ports(self.conn) if fn in (add_account_case, edit_account_case, rest_account_case) else self.conn
        with transaction(self.conn):
            return fn(ports, *args, **kwargs)

    def samples(self):
        return self.conn.execute("SELECT window, utilization, resets_at, observed_at FROM account_usage_samples"
                                 " ORDER BY id").fetchall()

    def test_record_rate_limited_rests_account(self):
        # Catches: a hit limit recorded but the account left ready, or rested until the wrong window's reset.
        answer = self.do(record, "A", event("rate_limited", five=1.0), "squad", NOW)
        self.assertEqual(answer, {"limited": True, "resets_at": FIVE_RESET})
        self.assertEqual(show(settings_ports(self.conn), NOW)["accounts"][0]["resting_until"], FIVE_RESET)
        self.assertEqual(len(self.samples()), 2)
        self.assertEqual(self.do(record, "B", EVENT, "squad", NOW), {"limited": False, "resets_at": None})
        self.assertIsNone(show(settings_ports(self.conn), NOW)["accounts"][1]["resting_until"])

    def test_record_two_limited_windows_one_without_reset(self):
        # Catches: last_error naming a window whose reset is not the one the account rests until.
        data = json.loads(event("rejected", five=1.0))
        del data["rate_limit_info"]["unifiedWindows"]["five_hour"]["resetsAt"]
        data["rate_limit_info"]["unifiedWindows"]["seven_day"]["status"] = "rejected"
        answer = self.do(record, "A", json.dumps(data), "squad", NOW)
        self.assertEqual(answer, {"limited": True, "resets_at": SEVEN_RESET})
        account = show(settings_ports(self.conn), NOW)["accounts"][0]
        self.assertEqual((account["resting_until"], account["last_error"]),
                         (SEVEN_RESET, "usage limit: seven_day rejected"))

    def test_record_unknown_limited_window_rests_without_sample(self):
        # Catches: a limited window the board does not chart (seven_day_opus) leaving the account ready.
        data = json.loads(EVENT)
        data["rate_limit_info"]["unifiedWindows"]["seven_day_opus"] = {"status": "rejected", "resetsAt": 1796648400}
        self.assertEqual(self.do(record, "A", json.dumps(data), "squad", NOW),
                         {"limited": True, "resets_at": FIVE_RESET})
        self.assertEqual(show(settings_ports(self.conn), NOW)["accounts"][0]["resting_until"], FIVE_RESET)
        self.assertEqual(sorted(r["window"] for r in self.samples()), ["five_hour", "seven_day"])
        top = json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rejected", "rateLimitType": "seven_day_opus"}})   # no reset: rest one hour
        self.assertEqual(self.do(record, "B", top, "squad", NOW),
                         {"limited": True, "resets_at": "2026-12-07T11:00:00.000Z"})
        self.assertEqual(show(settings_ports(self.conn), NOW)["accounts"][1]["resting_until"], "2026-12-07T11:00:00.000Z")

    def test_record_never_shortens_a_rest(self):
        # Catches: a run's 5h limit overwriting an operator's longer rest.
        self.do(rest_account_case, "A", "2026-12-08T10:00:00Z", "operator", "web")
        self.do(record, "A", event("rejected", five=1.0), "squad", NOW)
        account = show(settings_ports(self.conn), NOW)["accounts"][0]
        self.assertEqual((account["resting_until"], account["last_error"]), ("2026-12-08T10:00:00.000Z", "operator"))
        self.do(rest_account_case, "B", "2026-12-07T09:00:00Z", "old", "web")   # already past: replaced
        self.do(record, "B", event("rejected", five=1.0), "squad", NOW)
        self.assertEqual(show(settings_ports(self.conn), NOW)["accounts"][1]["resting_until"], FIVE_RESET)

    def test_record_prunes_old_samples(self):
        # Catches: samples piling up forever.
        self.do(record, "A", EVENT, "squad", "2026-11-28T10:00:00Z")   # 9 days before NOW
        self.do(record, "A", EVENT, "squad", "2026-11-30T10:00:00Z")   # 7 days before NOW
        self.do(record, "A", EVENT, "squad", NOW)
        self.assertEqual(sorted({r["observed_at"][:10] for r in self.samples()}), ["2026-11-30", "2026-12-07"])

    def test_record_unknown_harness(self):
        with self.assertRaisesRegex(BoardError, "unknown harness 'codex'"):
            record(quota_ports(self.conn), "A", "{}", "t", NOW, harness="codex")


if __name__ == "__main__":
    unittest.main()
