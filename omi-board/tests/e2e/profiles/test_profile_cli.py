"""`squad-config profile` and `pick` through the CLI, end to end."""
import io
import json
import tempfile
import unittest
from unittest import mock

from helpers import make_root, run_cli, run_cli_json

SECRET = "sk-abc12345"


def with_stdin(text, fn, *args):
    with mock.patch("sys.stdin", io.StringIO(text)):
        return fn(*args)


class ProfileCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def add_x(self, on=True):
        out = with_stdin(SECRET + "\n", run_cli_json, self.root, "squad-config", "account", "add", "x",
                         "--kind", "subscription", "--secret", "-")
        run_cli_json(self.root, "squad-config", "account", "models", "x", "--add", "sonnet", "--add", "opus", "--add", "haiku")
        run_cli_json(self.root, "squad-config", "account", "edit", "x", "--enable")
        for p in (("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low") if on else ()):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")
        return out

    def test_profile_account_none_unpins(self):
        # Catches: `--account none` taken as an account named "none".
        self.add_x()
        run_cli_json(self.root, "squad-config", "profile", "add", "p", "--role", "engineer", "--model", "sonnet",
                     "--effort", "low", "--account", "none")
        run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--account", "x")
        out = run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--account", "none")
        self.assertIsNone(out["account"])
        run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--account", "x")
        self.assertIsNone(run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--no-account")["account"])

    def test_profile_edit_disable_enable(self):
        run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--enable")
        for p in ("engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")
        out = run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--disable")
        self.assertFalse(out["enabled"])
        lines = run_cli(self.root, "squad-config", "profile", "list")[1].splitlines()
        self.assertIn("engineer", [ln.split()[0] for ln in lines if ln.endswith("  off")])
        self.assertEqual(sum(ln.startswith("engineer  ") and ln.endswith("  off") for ln in lines), 1)
        out = run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--enable")
        self.assertTrue(out["enabled"])
        self.assertFalse(any(ln.startswith("engineer  ") and ln.endswith("  off")
                             for ln in run_cli(self.root, "squad-config", "profile", "list")[1].splitlines()))

    def test_pick_by_role_and_level(self):
        # Catches: omi-squad unable to ask for a level's profile from the CLI, or a bad call accepted.
        self.add_x()
        out = run_cli_json(self.root, "squad-config", "pick", "--role", "reviewer", "--level", "medium")
        self.assertEqual((out["profile"], out["level"], out["account"]), ("reviewer-medium", "medium", "x"))
        code, _, err = run_cli(self.root, "squad-config", "pick", "--role", "engineer", "--level", "high")
        self.assertEqual(code, 0, err)
        self.assertEqual(run_cli_json(self.root, "squad-config", "pick", "--role", "engineer", "--level", "low")["level"],
                         "low")
        run_cli_json(self.root, "squad-config", "profile", "remove", "engineer-low")
        code, _, err = run_cli(self.root, "squad-config", "pick", "--role", "engineer", "--level", "low")
        self.assertEqual(code, 1)
        self.assertIn("quota: no engineer profile of level low can run", err)
        for args in ((), ("--role", "engineer"), ("engineer", "--role", "engineer", "--level", "low")):
            code, _, err = run_cli(self.root, "squad-config", "pick", *args)
            self.assertEqual(code, 1, args)
            self.assertNotIn("quota:", err)

    def test_pick_skips_account_under_min_balance(self):
        # Catches: squad-config pick ignoring the stored balance and handing out an account at its minimum.
        from omi_board.shared.adapters.sqlite.connection import open_board
        self.add_x()
        for name in ("huy", "other"):
            with_stdin("sk-" + name + "-0000\n", run_cli_json, self.root, "squad-config", "account", "add", name,
                       "--kind", "api", "--protocol", "anthropic-messages", "--base-url", "https://x.test", "--secret", "-",
                       "--quota-source", "huyide-key-usage")
            run_cli_json(self.root, "squad-config", "account", "models", name, "--add", "m")
            run_cli_json(self.root, "squad-config", "account", "edit", name, "--enable")
        run_cli_json(self.root, "squad-config", "profile", "edit", "engineer-low", "--disable")
        for name, pin in (("p1", "huy"), ("p2", "other")):
            run_cli_json(self.root, "squad-config", "profile", "add", name, "--role", "engineer", "--model", "m",
                         "--effort", "low", "--level", "low", "--account", pin)
        conn = open_board(self.root)
        try:
            with conn:
                aid = conn.execute("SELECT id FROM accounts WHERE name='huy'").fetchone()[0]
                conn.execute("UPDATE accounts SET min_balance=10 WHERE name='huy'")
                conn.execute("INSERT INTO account_balance_samples(account_id, amount, unit, observed_at, source)"
                             " VALUES (?,?,?,?,?)", (aid, 5.0, "usd", "2999-01-01T00:00:00.000Z", "read"))
        finally:
            conn.close()
        out = run_cli_json(self.root, "squad-config", "pick", "--role", "engineer", "--level", "low")
        self.assertEqual(out["profile"], "p2")

    def test_pick_without_account_is_quota_exit_1(self):
        run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--enable")
        code, _, err = run_cli(self.root, "squad-config", "pick", "engineer")
        self.assertEqual(code, 1)
        self.assertIn("quota:", err)

    def test_pick_returns_account(self):
        self.add_x()
        out = run_cli_json(self.root, "squad-config", "pick", "engineer")
        self.assertEqual((out["account"], out["model"], out["kind"]), ("x", "sonnet", "subscription"))
        self.assertEqual(out["level"], "medium")
        self.assertNotIn(SECRET, json.dumps(out))

    def test_pick_stops_at_the_threshold(self):
        # Catches: a stored sample above quota_stop's threshold not stopping the pick, or stop staying on when off.
        from datetime import datetime, timedelta, timezone
        from omi_board.shared.adapters.sqlite.connection import open_board
        from omi_board.shared.domain.stamps import stamp
        self.add_x()
        run_cli_json(self.root, "squad-config", "set", "quota_threshold", "70")
        run_cli_json(self.root, "squad-config", "set", "quota_stop", "on")
        now = datetime.now(timezone.utc)
        reset = stamp(now + timedelta(hours=5))
        conn = open_board(self.root)
        try:
            aid = conn.execute("SELECT id FROM accounts WHERE name='x'").fetchone()[0]
            with conn:
                conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, resets_at, status,"
                             " observed_at, source) VALUES (?,?,?,?,?,?,?)",
                             (aid, "five_hour", 0.75, reset, "allowed", stamp(now), "read"))
        finally:
            conn.close()
        code, _, err = run_cli(self.root, "squad-config", "pick", "engineer")
        self.assertEqual(code, 1, err)
        self.assertIn(f"omi-board: quota: every subscription over the quota threshold, resting until {reset}", err)
        code, _, err = run_cli(self.root, "squad-config", "pick", "--role", "engineer", "--level", "medium")
        self.assertEqual(code, 1, err)
        self.assertIn("omi-board: quota: no engineer profile of level medium can run"
                      f"; engineer: over the quota threshold, resting until {reset}", err)
        run_cli_json(self.root, "squad-config", "set", "quota_stop", "off")
        code, out, err = run_cli(self.root, "squad-config", "pick", "engineer")
        self.assertEqual(code, 0, err)
        self.assertIn("x (subscription)", out)

    def test_profile_level_and_move(self):
        # Catches: --level or `profile move` missing from the CLI.
        run_cli_json(self.root, "squad-config", "profile", "add", "a", "--role", "engineer", "--model", "haiku",
                     "--effort", "low", "--level", "low")
        run_cli_json(self.root, "squad-config", "profile", "add", "b", "--role", "engineer", "--model", "haiku",
                     "--effort", "low", "--level", "low")
        out = run_cli_json(self.root, "squad-config", "profile", "move", "b", "1")
        self.assertEqual([(p["name"], p["position"]) for p in out if p["level"] == "low"], [("b", 1), ("engineer-low", 2), ("a", 3)])
        edited = run_cli_json(self.root, "squad-config", "profile", "edit", "a", "--level", "high")
        self.assertEqual((edited["level"], edited["position"]), ("high", 2))
        code, out, _ = run_cli(self.root, "squad-config", "profile", "list")
        self.assertIn("b  engineer  low #1", out)


    def test_profile_off_hours_cli(self):
        # Catches: --off-hours dropped on add or edit, a bad range accepted, or show --json missing off_until.
        off = "mon-fri 08:00-11:00,13:00-17:00"
        run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--enable")
        code, out, err = run_cli(self.root, "squad-config", "profile", "edit", "engineer", "--off-hours", off)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.strip().endswith("  off hours " + off), out)
        show = run_cli(self.root, "squad-config", "show")[1]
        line = next(ln for ln in show.splitlines() if ln.startswith("  engineer  "))
        self.assertTrue(line.endswith("  off hours " + off), line)
        code, out, err = run_cli(self.root, "squad-config", "profile", "edit", "engineer", "--off-hours", "none")
        self.assertEqual(code, 0, err)
        self.assertNotIn("off hours", out)
        code, out, err = run_cli(self.root, "squad-config", "profile", "edit", "engineer",
                                 "--off-hours", "mon-fri 11:00-08:00")
        self.assertEqual(code, 1)
        self.assertIn("must end after it starts", err)
        self.assertIn("mon-fri 08:00-11:00,13:00-17:00", err)
        run_cli(self.root, "squad-config", "profile", "edit", "engineer", "--off-hours", off)
        edited = run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--level", "low")
        self.assertEqual(edited["off_hours"], off)
        code, out, err = run_cli(self.root, "squad-config", "profile", "add", "p", "--role", "engineer",
                                 "--model", "sonnet", "--effort", "low", "--off-hours", "sat 9:00-10:00")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.strip().endswith("  off hours sat 09:00-10:00"), out)
        shown = run_cli_json(self.root, "squad-config", "show")
        self.assertIn("off_until", next(p for p in shown["profiles"] if p["name"] == "p"))
        listed = run_cli_json(self.root, "squad-config", "profile", "list")
        self.assertTrue(all("off_until" not in p for p in listed))


if __name__ == "__main__":
    unittest.main()
