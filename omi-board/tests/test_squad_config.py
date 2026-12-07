"""omi_board.squad_config: defaults, account and profile rules, secrets kept out of show/history, pick."""
import json
import tempfile
import unittest

from helpers import make_root
from omi_board import squad_config as sc
from omi_board.agent_runs import start_run
from omi_board.items import add_item
from omi_board.store import BoardError, open_board, transaction

NOW = "2026-12-07T10:00:00Z"
PAST = "2026-12-07T09:00:00Z"
LATER = "2026-12-07T12:00:00Z"
LATEST = "2026-12-07T15:00:00Z"
LATER_STORED = "2026-12-07T12:00:00.000Z"   # the board stamp format
SECRET = "sk-abc12345"


class SquadConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        with transaction(self.conn):
            return fn(self.conn, *args, **kwargs)

    def sub(self, name, **kwargs):
        return self.do(sc.add_account, name, "subscription", "t", secret=f"tok-{name}-0000", **kwargs)

    def test_fresh_show_is_defaults(self):
        shown = sc.show(self.conn, NOW)
        self.assertEqual(shown["settings"], sc.DEFAULTS)
        self.assertEqual(shown["profiles"], sc.DEFAULT_PROFILES)
        self.assertEqual(shown["accounts"], [])
        self.assertEqual(shown["history"], [])
        self.assertEqual([(p["name"], p["model"], p["effort"]) for p in shown["profiles"]],
                         [("engineer", "sonnet", "medium"), ("engineer-deep", "opus", "high"),
                          ("reviewer", "opus", "high")])

    def test_settings_rules(self):
        self.do(sc.set_setting, "max_parallel", "3", "t")
        self.do(sc.set_setting, "quota_threshold", 80, "t")
        self.assertEqual(sc.show(self.conn, NOW)["settings"]["max_parallel"], 3)
        self.assertEqual(sc.show(self.conn, NOW)["settings"]["quota_threshold"], 80)
        for key, value in (("runner", "local"), ("max_parallel", "0"), ("max_attempts", "1.5"),
                           ("quota_threshold", "101"), ("quota_threshold", "0"), ("colour", "red"),
                           ("max_parallel", "²")):
            with self.assertRaises(BoardError, msg=(key, value)):
                self.do(sc.set_setting, key, value, "t")

    def test_secret_never_in_show_or_history(self):
        account = self.do(sc.add_account, "A", "subscription", "t", secret=SECRET)
        self.do(sc.edit_account, "A", "t", secret="sk-xyz98765")
        blob = json.dumps([account, sc.show(self.conn, NOW)])
        events = json.dumps([tuple(r) for r in self.conn.execute("SELECT * FROM settings_events")])
        for text in (blob, events):
            self.assertNotIn(SECRET, text); self.assertNotIn("sk-xyz98765", text)
        shown = sc.show(self.conn, NOW)["accounts"][0]
        self.assertEqual((shown["secret_hint"], shown["has_secret"]), ("…8765", True))
        self.assertEqual(shown["models"], list(sc.SUBSCRIPTION_MODELS))
        self.assertEqual(shown["priority"], 1)
        self.assertIn(("secret", None, "changed"),
                      [(h["field"], h["old"], h["new"]) for h in sc.show(self.conn, NOW)["history"]])
        self.assertEqual(sc.secret_of(self.conn, "A"), "sk-xyz98765")

    def test_secret_change_and_clear_logged(self):
        # Catches: clearing or replacing a secret leaving no history row.
        self.do(sc.add_account, "A", "subscription", "t", secret=SECRET)
        self.do(sc.edit_account, "A", "t", secret="sk-xyz98765")
        self.do(sc.edit_account, "A", "t", secret=None)
        rows = [tuple(r) for r in self.conn.execute(
            "SELECT old_value, new_value FROM settings_events WHERE field='secret' ORDER BY id")]
        self.assertEqual(rows, [(None, "changed"), ("changed", "changed"), ("changed", None)])
        self.assertFalse(sc.show(self.conn, NOW)["accounts"][0]["has_secret"])

    def test_api_account_rules(self):
        with self.assertRaisesRegex(BoardError, "base_url"):
            self.do(sc.add_account, "oa", "api", "t", protocol="openai-chat", secret=SECRET)
        with self.assertRaisesRegex(BoardError, "protocol"):
            self.do(sc.add_account, "np", "api", "t", base_url="https://x", secret=SECRET)
        with self.assertRaisesRegex(BoardError, "auth_header"):
            self.do(sc.add_account, "ah", "api", "t", protocol="openai-chat", auth_header="x-api-key",
                    base_url="https://x")
        with self.assertRaisesRegex(BoardError, "priority"):
            self.do(sc.add_account, "pr", "api", "t", protocol="google", base_url="https://x", priority=1)
        with self.assertRaisesRegex(BoardError, "subscription"):
            self.do(sc.add_account, "sb", "subscription", "t", base_url="https://x")
        anthropic = self.do(sc.add_account, "anth", "api", "t", protocol="anthropic-messages",
                            auth_header="x-api-key", secret=SECRET)
        self.assertEqual((anthropic["base_url"], anthropic["priority"], anthropic["models"]), (None, None, []))
        deepseek = self.do(sc.add_account, "ds", "api", "t", protocol="anthropic-messages",
                           base_url="https://api.deepseek.com/anthropic")
        self.assertEqual(deepseek["auth_header"], "bearer")

    def test_profile_pin_rules(self):
        self.do(sc.add_account, "oa", "api", "t", protocol="openai-chat", base_url="https://x", secret=SECRET,
                models=["gpt-x"])
        with self.assertRaisesRegex(BoardError, "openai-chat"):
            self.do(sc.add_profile, "p", "engineer", "gpt-x", "high", "t", account="oa")
        self.do(sc.add_account, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d",
                secret=SECRET, models=["deepseek-chat"])
        with self.assertRaisesRegex(BoardError, "opus"):
            self.do(sc.add_profile, "p", "engineer", "opus", "high", "t", account="ds")
        self.do(sc.add_profile, "p", "engineer", "deepseek-chat", "high", "t", account="ds")
        names = [p["name"] for p in sc.show(self.conn, NOW)["profiles"]]
        self.assertEqual(names, ["engineer", "engineer-deep", "reviewer", "p"])   # defaults kept on first write

    def test_unpinned_model_on_every_subscription(self):
        self.sub("A")
        with self.assertRaisesRegex(BoardError, "A"):
            self.do(sc.add_profile, "x", "engineer", "claude-opus-5-5", "high", "t")
        with self.assertRaisesRegex(BoardError, "engineer"):
            self.do(sc.set_models, "A", "t", remove=["sonnet"])

    def test_set_models_fast(self):
        self.sub("A")
        with self.assertRaisesRegex(BoardError, "x"):
            self.do(sc.set_models, "A", "t", fast="x")
        self.do(sc.set_models, "A", "t", add=["claude-haiku-4-5"], fast="claude-haiku-4-5")
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["fast_model"], "claude-haiku-4-5")
        self.do(sc.set_models, "A", "t", remove=["claude-haiku-4-5"])
        shown = sc.show(self.conn, NOW)["accounts"][0]
        self.assertEqual((shown["fast_model"], shown["models"]), (None, list(sc.SUBSCRIPTION_MODELS)))

    def test_remove_pinned_account_refused(self):
        self.sub("A")
        self.do(sc.add_profile, "pinned", "engineer", "opus", "high", "t", account="A")
        with self.assertRaisesRegex(BoardError, "pinned"):
            self.do(sc.remove_account, "A", "t")
        self.do(sc.edit_profile, "pinned", "t", account=None)
        self.do(sc.remove_account, "A", "t")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM account_models").fetchone()[0], 0)

    def test_required_profiles_kept(self):
        # Catches: omi-squad finding no engineer / engineer-deep / reviewer profile by name, or one re-roled.
        self.do(sc.add_profile, "spare", "reviewer", "opus", "high", "t")
        for name, role in (("engineer", "reviewer"), ("engineer-deep", "reviewer"), ("reviewer", "engineer")):
            message = (f"^profile '{name}' is required by omi-squad: add it back with"
                       f" 'squad-config profile add {name} \\.\\.\\.'$")
            with self.assertRaisesRegex(BoardError, message):
                self.do(sc.remove_profile, name, "t")
            with self.assertRaisesRegex(BoardError, message):
                self.do(sc.edit_profile, name, "t", rename=name + "-x")
            with self.assertRaisesRegex(BoardError, message):
                self.do(sc.edit_profile, name, "t", role=role)
        self.assertEqual([p["name"] for p in sc.show(self.conn, NOW)["profiles"]],
                         list(sc.REQUIRED_PROFILES) + ["spare"])
        self.do(sc.remove_profile, "spare", "t")
        self.do(sc.edit_profile, "engineer", "t", effort="high")   # other fields stay editable

    def test_account_rename_moves_run_history(self):
        # Catches: runs of a renamed account left under a name no account has any more.
        self.sub("A"); self.sub("C")
        key = self.do(add_item, "OMI", "task", "t")
        for account in ("A", "A", "C"):
            self.do(start_run, key, account=account)
        self.do(sc.edit_account, "A", "t", rename="B")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT account FROM agent_runs ORDER BY id")],
                         ["B", "B", "C"])

    def test_secret_cleaned_and_header_safe(self):
        # Catches: a BOM or CRLF from a Windows pipe stored in the secret, or a secret no HTTP header can carry.
        self.do(sc.add_account, "A", "subscription", "t", secret="\ufefftok\r\n")
        self.assertEqual(sc.secret_of(self.conn, "A"), "tok")
        for write in (lambda: sc.add_account(self.conn, "B", "subscription", "t", secret="tok\u2028x"),
                      lambda: sc.edit_account(self.conn, "A", "t", secret="tok\u2028x")):
            with self.assertRaisesRegex(BoardError, "^secret has a character that cannot go in an HTTP header$"):
                with transaction(self.conn):
                    write()
        self.assertEqual(sc.secret_of(self.conn, "A"), "tok")

    def test_pinned_disabled_is_quota(self):
        # Catches: a turned-off pinned account stopping omi-squad as an error instead of a quota stop.
        self.sub("A")
        self.do(sc.add_profile, "pinned", "engineer", "opus", "high", "t", account="A")
        self.do(sc.edit_account, "A", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "^quota: account 'A' pinned by profile pinned is turned off$"):
            sc.pick(self.conn, "pinned", NOW)
        self.do(sc.edit_account, "A", "t", enabled=True, secret=None)
        with self.assertRaisesRegex(BoardError, "^account 'A' pinned by profile pinned has no secret$"):
            sc.pick(self.conn, "pinned", NOW)

    def test_move_account_renumbers(self):
        for name in ("A", "B", "C"):
            self.sub(name)
        with self.assertRaisesRegex(BoardError, "priority"):   # isdigit() but not int(): no ValueError
            self.do(sc.move_account, "C", "²", "t")
        self.do(sc.move_account, "C", 1, "t")
        self.assertEqual([(a["name"], a["priority"]) for a in sc.show(self.conn, NOW)["accounts"]],
                         [("C", 1), ("A", 2), ("B", 3)])

    def test_pick_order_and_resting(self):
        self.sub("A"); self.sub("B")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW)["account"], "A")
        self.do(sc.rest_account, "A", LATER, "limit", "t")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW)["account"], "B")
        self.do(sc.rest_account, "A", PAST, "limit", "t")
        picked = sc.pick(self.conn, "engineer", NOW)
        self.assertEqual(picked["account"], "A")
        self.assertEqual({k: picked[k] for k in ("profile", "role", "harness", "model", "effort", "kind")},
                         {"profile": "engineer", "role": "engineer", "harness": "claudecode", "model": "sonnet",
                          "effort": "medium", "kind": "subscription"})
        self.do(sc.rest_account, "A", LATEST, "limit", "t")
        self.do(sc.rest_account, "B", LATER, "limit", "t")
        with self.assertRaisesRegex(BoardError, f"quota: every subscription resting until {LATER_STORED}"):
            sc.pick(self.conn, "engineer", NOW)

    def test_rest_until_normalised(self):
        # Catches: "+00:00" or fractional-second times compared as text against a "Z" now giving the wrong order.
        self.sub("A"); self.sub("B")
        self.do(sc.rest_account, "A", "2026-12-07T14:00:00+02:00", "limit", "t")   # 12:00 UTC
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["resting_until"], LATER_STORED)
        self.do(sc.rest_account, "A", "2026-12-07T10:00:00.500Z", "limit", "t")
        self.assertEqual(sc.pick(self.conn, "engineer", "2026-12-07T10:00:00Z")["account"], "B")   # still resting
        self.assertEqual(sc.pick(self.conn, "engineer", "2026-12-07T10:00:00.600+00:00")["account"], "A")
        for bad in ("2026-12-07T12:00:00", "tomorrow"):
            with self.assertRaisesRegex(BoardError, "time"):
                self.do(sc.rest_account, "A", bad, "limit", "t")
        self.do(sc.rest_account, "A", None, None, "t")   # clears
        self.assertIsNone(sc.show(self.conn, NOW)["accounts"][0]["resting_until"])

    def test_pick_threshold(self):
        self.sub("A"); self.sub("B")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 0.95})["account"], "B")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 0.95, "B": 0.97})["account"], "A")
        self.do(sc.set_setting, "quota_threshold", 100, "t")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 1.0})["account"], "A")

    def test_pick_without_accounts_is_quota(self):
        with self.assertRaisesRegex(BoardError, "^quota:"):
            sc.pick(self.conn, "engineer", NOW)

    def test_pinned_api_only_by_its_profile(self):
        self.do(sc.add_account, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d",
                secret=SECRET, models=["deepseek-chat"], )
        self.do(sc.set_models, "ds", "t", fast="deepseek-chat")
        self.do(sc.add_profile, "cheap", "engineer", "deepseek-chat", "high", "t", account="ds")
        with self.assertRaisesRegex(BoardError, "^quota:"):
            sc.pick(self.conn, "engineer", NOW)
        picked = sc.pick(self.conn, "cheap", NOW)
        self.assertEqual((picked["account"], picked["protocol"], picked["auth_header"], picked["base_url"],
                          picked["fast_model"]), ("ds", "anthropic-messages", "bearer", "https://d", "deepseek-chat"))
        self.do(sc.rest_account, "ds", LATER, "limit", "t")
        with self.assertRaisesRegex(BoardError, f"quota: ds resting until {LATER_STORED}"):
            sc.pick(self.conn, "cheap", NOW)


if __name__ == "__main__":
    unittest.main()
