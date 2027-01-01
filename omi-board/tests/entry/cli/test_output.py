"""entry/cli/output.py: the moved output helpers keep today's text."""
import unittest

from omi_board.entry.cli.output import _account_line, _changed, _finding_line, _profile_line, _show_text, _table, _usage_text


def _item(**fields):
    base = {"key": "OMI-1", "kind": "task", "title": "T", "status": "todo", "stage": None,
            "level": None, "effective_level": "low", "waits_for": []}
    return {**base, **fields}


class Output(unittest.TestCase):
    def test_changed_formats_key_and_fields(self):
        # Catches: edit/move/assign lines changing shape after the move.
        self.assertEqual(_changed("OMI-1", ["status"]), ({"key": "OMI-1", "changed": ["status"]}, "OMI-1: status"))
        self.assertEqual(_changed("OMI-1", []), ({"key": "OMI-1", "changed": []}, "OMI-1: no change"))

    def test_account_line_suggests_a_quota_source(self):
        a = {"name": "HuyIDE-v2", "kind": "api", "protocol": "anthropic-messages", "base_url": "https://gateway.huyide.pro/v1",
             "secret_hint": "…ab", "enabled": True, "resting_until": None, "models": ["m"], "fast_model": None,
             "priority": None, "suggested_source": "huyide-key-usage"}
        self.assertTrue(_account_line(a).endswith("  no quota source: squad-config account edit HuyIDE-v2 --quota-source huyide-key-usage"))
        self.assertNotIn("no quota source", _account_line({**a, "suggested_source": None}))

    def test_finding_line_formats_location(self):
        # Catches: `finding list` lines losing the repo/file:line shape after the move.
        row = {"key": "F-1", "status": "open", "severity": "nit", "repo": "", "file": "a.py",
               "line_start": 3, "line_end": None, "text": "hi"}
        self.assertEqual(_finding_line(row), "F-1  open  nit  ./a.py:L3  hi")

    def test_usage_text_balance_only(self):
        usage = {"five_hour": None, "seven_day": None, "hourly": None, "weekly": None,
                 "balance": {"amount": 58675905, "unit": "tokens", "expires_at": "2027-01-09T00:05:29Z"}}
        self.assertEqual(_usage_text("huy", usage), "huy: balance 58675905 tokens expires 2027-01-09T00:05:29Z")

    def test_usage_text_hourly_then_balance(self):
        usage = {"five_hour": None, "hourly": {"utilization": 0.95, "resets_at": "t"},
                 "seven_day": None, "weekly": None,
                 "balance": {"amount": 1, "unit": "tokens", "expires_at": None}}
        self.assertEqual(_usage_text("huy", usage), "huy: hourly 95% resets t, balance 1 tokens")

    def test_usage_text_subscription_windows(self):
        usage = {"five_hour": {"utilization": 0.5, "resets_at": "a"}, "hourly": None,
                 "seven_day": {"utilization": 0.2, "resets_at": "b"}, "weekly": None, "balance": None}
        self.assertEqual(_usage_text("huy", usage), "huy: five_hour 50% resets a, seven_day 20% resets b")

    def test_usage_text_monthly(self):
        # Catches: the monthly window of an OpenCode Go plan missing from the CLI's quota line.
        usage = {"weekly": {"utilization": 0.2, "resets_at": "b"}, "monthly": {"utilization": 0.6, "resets_at": "c"}}
        self.assertEqual(_usage_text("go", usage), "go: weekly 20% resets b, monthly 60% resets c")

    def test_usage_text_unknown(self):
        usage = {"five_hour": None, "hourly": None, "seven_day": None, "weekly": None, "balance": None}
        self.assertEqual(_usage_text("huy", usage), "huy: unknown")

    def test_show_text_says_ready_or_waiting_and_names_waits(self):
        ready = _show_text(_item()).splitlines()
        self.assertIn("status: ready", ready)
        self.assertFalse([line for line in ready if line.startswith("waiting for:")])
        waiting = _show_text(_item(waits_for=["OMI-1", "OMI-2"])).splitlines()
        self.assertIn("status: waiting", waiting)
        self.assertIn("waiting for: OMI-1, OMI-2", waiting)

    def test_show_text_explains_an_in_review_parent(self):
        cases = ((None, "plan review to come"),
                 ({"state": "running", "findings": None}, "plan review running"),
                 ({"state": "open", "findings": 2}, "plan review: 2 open findings"),
                 ({"state": "clean", "findings": None}, "waits for quality control"))
        for review, expected in cases:
            lines = _show_text(_item(kind="feature", status="in_review", has_plan=True,
                                     plan_review=review)).splitlines()
            self.assertIn(expected, lines)
        task = _show_text(_item(kind="task", status="in_review")).splitlines()
        self.assertNotIn("plan review to come", task)
        no_plan = _show_text(_item(kind="feature", status="in_review")).splitlines()
        self.assertFalse([line for line in no_plan
                          if line.startswith(("plan review", "waits for quality control"))])

    def test_table_shows_ready_and_waiting_never_todo(self):
        text = _table([_item(key="OMI-1"), _item(key="OMI-2", waits_for=["OMI-1"])])
        self.assertNotIn("todo", text)
        rows = {line.split()[0]: line for line in text.splitlines()[1:]}
        self.assertIn("ready", rows["OMI-1"])
        self.assertIn("waiting", rows["OMI-2"])

    def test_profile_line_shows_off_hours_before_off(self):
        # Catches: off hours missing from the line, or printed after the profile's off switch.
        p = {"name": "p", "role": "engineer", "level": "low", "position": 1, "harness": "claudecode",
             "model": "sonnet", "effort": "low", "account": "x", "enabled": True, "off_hours": None}
        base = "p  engineer  low #1  claudecode  sonnet  low  account x"
        self.assertEqual(_profile_line(p), base)
        self.assertEqual(_profile_line({**p, "off_hours": "mon-fri 08:00-11:00,13:00-17:00"}),
                         base + "  off hours mon-fri 08:00-11:00,13:00-17:00")
        self.assertEqual(_profile_line({**p, "enabled": False, "off_hours": "sat 09:00-10:00"}),
                         base + "  off hours sat 09:00-10:00  off")


if __name__ == "__main__":
    unittest.main()
