"""omi_board.squad_config: defaults, account and profile rules, secrets kept out of show/history, pick."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from helpers import make_root
from omi_board import squad_config as sc
from omi_board.runs.use_cases.record_run import start_run
from omi_board.entry.wiring import accounts_ports, items_ports, quota_ports, runs_ports
from omi_board.quota.use_cases.record import record
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.move_account import move_account as move_account_case
from omi_board.accounts.use_cases.remove_account import remove_account as remove_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.accounts.use_cases.secret_of import secret_of as secret_of_case
from omi_board.accounts.use_cases.set_models import set_models as set_models_case
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError, RootError

NOW = "2026-12-07T10:00:00Z"
PAST = "2026-12-07T09:00:00Z"
LATER = "2026-12-07T12:00:00Z"
LATEST = "2026-12-07T15:00:00Z"
LATER_STORED = "2026-12-07T12:00:00.000Z"   # the board stamp format
SECRET = "sk-abc12345"
RATE_LIMIT_EVENT = (Path(__file__).resolve().parent / "fixtures" / "rate_limit_event.jsonl").read_text(
    encoding="utf-8").splitlines()[1]


class SquadConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))

    def turn_on_defaults(self):
        """Default profiles are stored off; most tests need them on."""
        with transaction(self.conn):
            for p in sc.DEFAULT_PROFILES:
                sc.edit_profile(self.conn, p["name"], "t", enabled=True)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        if fn is add_item:
            ports = items_ports(self.conn)
        elif fn is start_run:
            ports = runs_ports(self.conn)
        elif fn is record:
            ports = quota_ports(self.conn)
        elif fn in (add_account_case, edit_account_case, move_account_case, remove_account_case,
                    rest_account_case, secret_of_case, set_models_case):
            ports = accounts_ports(self.conn)
        else:
            ports = self.conn
        with transaction(self.conn):
            return fn(ports, *args, **kwargs)

    def sub(self, name, **kwargs):
        kwargs.setdefault("models", ["sonnet", "opus", "haiku"])
        self.turn_on_defaults()
        return self.do(add_account_case, name, "subscription", "t", secret=f"tok-{name}-0000", **kwargs)

    def two_medium(self):
        self.sub("s")
        self.do(sc.add_profile, "engineer2", "engineer", "sonnet", "medium", "t", level="medium")

    def test_second_subscription_without_models_is_added_off(self):
        # Catches: a second subscription refused because the unpinned profile's model is not on it yet.
        self.do(add_account_case, "a", "subscription", "t", secret="tok-a-0000", models=["claude-sonnet-5-5", "opus"])
        self.do(edit_account_case, "a", "t", enabled=True)
        self.do(sc.edit_profile, "engineer", "t", model="claude-sonnet-5-5", enabled=True)
        b = self.do(add_account_case, "b", "subscription", "t", secret="tok-b-0000")
        self.assertFalse(b["enabled"])
        with self.assertRaises(BoardError):
            self.do(edit_account_case, "b", "t", enabled=True)
        self.assertFalse(accounts_ports(self.conn).accounts.account_dict(accounts_ports(self.conn).accounts.account("b"))["enabled"])
        self.do(set_models_case, "b", "t", add=["claude-sonnet-5-5"])
        self.assertTrue(self.do(edit_account_case, "b", "t", enabled=True)["enabled"])

    def test_second_subscription_takes_the_unpinned_alias_model(self):
        # Catches: the wizard's second subscription refused because the default engineer runs 'sonnet', not a full id.
        self.do(add_account_case, "A", "subscription", "t", secret="tok-A-0000", models=["sonnet", "opus"])
        self.do(edit_account_case, "A", "t", enabled=True)
        self.do(sc.edit_profile, "engineer", "t", enabled=True)
        self.do(add_account_case, "B", "subscription", "t", secret="tok-B-0000")
        self.do(set_models_case, "B", "t", add=["sonnet", "claude-sonnet-5-5"])
        self.assertTrue(self.do(edit_account_case, "B", "t", enabled=True)["enabled"])

    def test_pick_skips_profile_that_is_off(self):
        self.two_medium()
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW)["profile"], "engineer")
        self.do(sc.edit_profile, "engineer", "t", enabled=False)
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW)["profile"], "engineer2")

    def test_quality_control_role(self):
        qc = self.do(sc.add_profile, "qc2", "quality-control-engineer", "opus", "high", "t", level="high")
        self.assertEqual(qc["role"], "quality-control-engineer")
        self.do(sc.remove_profile, "qc2", "t")
        self.conn.execute("DELETE FROM profiles WHERE role='quality-control-engineer'")
        sc._check_profiles(self.conn)
        self.do(sc.add_profile, "quality-control-engineer", "quality-control-engineer", "opus", "high", "t", level="high")
        self.do(add_account_case, "s", "subscription", "t", secret="tok-s-0000", models=["opus"])
        self.do(sc.edit_profile, "quality-control-engineer", "t", enabled=True)
        self.assertEqual(sc.pick_for(self.conn, "quality-control-engineer", "high", NOW)["profile"], "quality-control-engineer")
        with self.assertRaisesRegex(BoardError, "profile quality-control-engineer: model 'opus' is not in subscription 's2'"):
            self.do(add_account_case, "s2", "subscription", "t", secret="tok-s2-0000", models=["sonnet"])

    def test_invalid_profile_role_error_is_quoted(self):
        with self.assertRaisesRegex(BoardError, "role 'invalid' must be one of"):
            self.do(sc.add_profile, "invalid-role", "invalid", "sonnet", "medium", "t")

    def test_off_profile_skips_model_check(self):
        self.do(sc.add_profile, "x", "engineer", "m9", "high", "t", level="medium")
        self.do(sc.edit_profile, "x", "t", enabled=False)
        self.do(add_account_case, "s", "subscription", "t", secret="tok-s-0000", models=["sonnet", "opus"])
        self.assertFalse(sc._profile(self.conn, "x")["enabled"])

    def test_turning_on_rechecks(self):
        self.do(sc.add_profile, "x", "engineer", "m9", "high", "t", level="medium")
        self.do(sc.edit_profile, "x", "t", enabled=False)
        self.do(add_account_case, "s", "subscription", "t", secret="tok-s-0000", models=["sonnet", "opus"])
        with self.assertRaisesRegex(BoardError, "model 'm9' is not in subscription 's'"):
            self.do(sc.edit_profile, "x", "t", enabled=True)
        self.assertFalse(sc._profile(self.conn, "x")["enabled"])

    def test_pick_forced_off_profile_refused(self):
        self.sub("s")
        self.do(sc.edit_profile, "engineer", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "profile engineer is off"):
            sc.pick(self.conn, "engineer", NOW)

    def test_off_profile_checks_harness(self):
        self.do(sc.edit_profile, "engineer", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "unknown harness"):
            self.do(sc.edit_profile, "engineer", "t", harness="nope")

    def test_off_profile_checks_model_not_empty(self):
        self.do(sc.edit_profile, "engineer", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "model cannot be empty"):
            self.do(sc.edit_profile, "engineer", "t", model=" ")

    def test_off_profile_checks_role(self):
        self.do(sc.edit_profile, "engineer", "t", enabled=False)
        with self.assertRaises(BoardError):   # a BoardError, not the table's sqlite3.IntegrityError
            self.do(sc.edit_profile, "engineer", "t", role="boss")

    def test_off_profile_opencode_needs_pin(self):
        self.do(sc.edit_profile, "engineer", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "opencode.*must pin an account"):
            self.do(sc.edit_profile, "engineer", "t", harness="opencode")

    def test_last_profile_may_be_turned_off(self):
        self.sub("s")
        shown = self.do(sc.edit_profile, "engineer", "t", enabled=False)
        self.assertFalse(shown["enabled"])
        with self.assertRaisesRegex(BoardError, "no engineer profile of level medium can run"):
            sc.pick_for(self.conn, "engineer", "medium", NOW)

    def test_all_profiles_of_a_level_off_named_in_error(self):
        self.sub("s")
        self.do(sc.add_profile, "reviewer2", "reviewer", "opus", "high", "t", level="high")
        for name in ("reviewer", "reviewer2"):
            self.do(sc.edit_profile, name, "t", enabled=False)
        with self.assertRaises(BoardError) as cm:
            sc.pick_for(self.conn, "reviewer", "high", NOW)
        for name in ("reviewer", "reviewer2"):
            self.assertIn(f"; {name}: off", str(cm.exception))

    def test_profile_off_logged(self):
        self.turn_on_defaults()
        self.do(sc.edit_profile, "engineer", "t", enabled=False)
        self.assertIn(("enabled", "True", "False"), [(h["field"], h["old"], h["new"]) for h in sc.show(self.conn, NOW)["history"]])
        self.assertTrue(all(p["enabled"] for p in sc.show(self.conn, NOW)["profiles"]
                            if p["name"] not in ("engineer", "quality-control-engineer")))

    def test_fresh_show_is_defaults(self):
        # Catches: a fresh board (no stored profiles) listing only DEFAULT_PROFILES, so the
        # quality-control-engineer profile shows up only after the first unrelated profile write.
        shown = sc.show(self.conn, NOW)
        self.assertEqual(shown["settings"], sc.DEFAULTS)
        self.assertEqual(sorted(shown["profiles"], key=lambda p: p["name"]),
                         sorted([*sc.DEFAULT_PROFILES, sc.QUALITY_CONTROL_PROFILE], key=lambda p: p["name"]))
        self.assertEqual(shown["accounts"], [])
        self.assertEqual(shown["history"], [])
        self.assertEqual([(p["name"], p["model"], p["effort"], p["level"], p["position"]) for p in shown["profiles"]],
                         [("engineer-deep", "opus", "high", "high", 1), ("reviewer", "opus", "high", "high", 1),
                          ("quality-control-engineer", "opus", "high", "high", 1),
                          ("engineer", "sonnet", "medium", "medium", 1),
                          ("reviewer-medium", "sonnet", "medium", "medium", 1),
                          ("engineer-low", "sonnet", "low", "low", 1)])

    def test_show_fills_usage(self):
        self.do(add_account_case, "A", "subscription", "t", secret="tok-A-secret-0000", models=["sonnet"])
        self.do(record, "A", RATE_LIMIT_EVENT, "squad", NOW)
        usage = sc.show(self.conn, NOW)["accounts"][0]["usage"]
        self.assertEqual(usage["five_hour"]["utilization"], 0.2)
        self.assertEqual(usage["seven_day"]["resets_at"], "2026-12-13T05:00:00.000Z")

    def test_show_has_harness_registry(self):
        self.sub("main")
        self.do(add_account_case, "ds", "api", "t", protocol="anthropic-messages", base_url="http://x/anthropic")
        shown = sc.show(self.conn, NOW)
        self.assertEqual(shown["harnesses"]["claudecode"]["accounts"], ["api:anthropic-messages", "claude-subscription"])
        by = {a["name"]: a for a in shown["accounts"]}
        self.assertEqual(by["main"]["read_cost"], "~8 input tokens per read")
        self.assertEqual(by["main"]["provider"], "claude-subscription")
        self.assertIsNone(by["ds"]["read_cost"])
        self.assertEqual([s["id"] for s in shown["subscriptions"]],
                         ["claude-subscription", "chatgpt-subscription", "google-ai-pro", "glm-coding-plan",
                          "kimi-subscription"])

    def test_defaults_are_off_and_subscription_gets_no_model(self):
        self.assertTrue(all(not p["enabled"] for p in sc.show(self.conn, NOW)["profiles"]
                            if p["role"] != "quality-control-engineer"))
        a = self.do(add_account_case, "s", "subscription", "user")
        self.assertEqual(a["models"], [])
        self.do(add_account_case, "t", "subscription", "user", models=["claude-sonnet-5-5"])
        self.assertTrue(all(not p["enabled"] for p in sc.show(self.conn, NOW)["profiles"]
                            if p["role"] != "quality-control-engineer"))

    def test_fresh_board_has_no_reviewer_low(self):
        # Catches: a low reviewer offered by default, though low risk tasks are not reviewed.
        self.assertNotIn("reviewer-low", [p["name"] for p in sc.DEFAULT_PROFILES])
        self.assertNotIn("reviewer-low", [p["name"] for p in sc.show(self.conn, NOW)["profiles"]])

    def test_upgraded_board_without_profiles_gets_low_defaults(self):
        # Catches: a board upgraded to the migration with no profile rows missing a low engineer or reviewer.
        self.assertEqual(self.conn.execute("SELECT count(*) FROM profiles").fetchone()[0], 0)
        self.do(sc.add_profile, "p", "engineer", "haiku", "low", "t")
        low = {(p["role"], p["name"]) for p in sc.show(self.conn, NOW)["profiles"] if p["level"] == "low"}
        self.assertEqual(low, {("engineer", "engineer-low")})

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

    def test_gate_slots_setting(self):
        # Catches: gate_slots missing from the defaults, accepting values outside 1..8, or a refusal text that differs.
        self.assertEqual(sc.show(self.conn, NOW)["settings"]["gate_slots"], 2)
        self.do(sc.set_setting, "gate_slots", "3", "t")
        self.assertEqual(sc.show(self.conn, NOW)["settings"]["gate_slots"], 3)
        for value in ("0", "9"):
            with self.assertRaises(BoardError) as cm:
                self.do(sc.set_setting, "gate_slots", value, "t")
            self.assertEqual(str(cm.exception), f"gate_slots '{value}' must be a whole number 1..8")

    def test_quota_refresh_minutes_setting(self):
        # Catches: the poller's interval missing from the defaults, refused by the table, or allowing a negative
        # or over-a-day value (0 turns the poller off).
        self.assertEqual(sc.show(self.conn, NOW)["settings"]["quota_refresh_minutes"], 10)
        for value in ("0", "1440"):
            self.do(sc.set_setting, "quota_refresh_minutes", value, "t")
            self.assertEqual(sc.show(self.conn, NOW)["settings"]["quota_refresh_minutes"], int(value))
        for value in ("-1", "1441", "x"):
            with self.assertRaises(BoardError) as cm:
                self.do(sc.set_setting, "quota_refresh_minutes", value, "t")
            self.assertEqual(str(cm.exception), f"quota_refresh_minutes '{value}' must be a whole number 0..1440")

    def test_secret_never_in_show_or_history(self):
        account = self.do(add_account_case, "A", "subscription", "t", secret=SECRET, models=["sonnet", "opus", "haiku"])
        self.do(edit_account_case, "A", "t", secret="sk-xyz98765")
        blob = json.dumps([account, sc.show(self.conn, NOW)])
        events = json.dumps([tuple(r) for r in self.conn.execute("SELECT * FROM settings_events")])
        for text in (blob, events):
            self.assertNotIn(SECRET, text); self.assertNotIn("sk-xyz98765", text)
        shown = sc.show(self.conn, NOW)["accounts"][0]
        self.assertEqual((shown["secret_hint"], shown["has_secret"]), ("...8765", True))
        self.assertEqual(shown["models"], ["sonnet", "opus", "haiku"])
        self.assertEqual(shown["priority"], 1)
        self.assertIn(("secret", None, "changed"),
                      [(h["field"], h["old"], h["new"]) for h in sc.show(self.conn, NOW)["history"]])
        self.assertEqual(self.do(secret_of_case, "A"), "sk-xyz98765")

    def test_secret_change_and_clear_logged(self):
        # Catches: clearing or replacing a secret leaving no history row.
        self.do(add_account_case, "A", "subscription", "t", secret=SECRET, models=["sonnet", "opus", "haiku"])
        self.do(edit_account_case, "A", "t", secret="sk-xyz98765")
        self.do(edit_account_case, "A", "t", secret=None)
        rows = [tuple(r) for r in self.conn.execute(
            "SELECT old_value, new_value FROM settings_events WHERE field='secret' ORDER BY id")]
        self.assertEqual(rows, [(None, "changed"), ("changed", "changed"), ("changed", None)])
        self.assertFalse(sc.show(self.conn, NOW)["accounts"][0]["has_secret"])

    def test_api_account_rules(self):
        with self.assertRaisesRegex(BoardError, "base_url"):
            self.do(add_account_case, "oa", "api", "t", protocol="openai-chat", secret=SECRET)
        with self.assertRaisesRegex(BoardError, "protocol"):
            self.do(add_account_case, "np", "api", "t", base_url="https://x", secret=SECRET)
        with self.assertRaisesRegex(BoardError, "auth_header"):
            self.do(add_account_case, "ah", "api", "t", protocol="openai-chat", auth_header="x-api-key",
                    base_url="https://x")
        with self.assertRaisesRegex(BoardError, "priority"):
            self.do(add_account_case, "pr", "api", "t", protocol="google", base_url="https://x", priority=1)
        with self.assertRaisesRegex(BoardError, "subscription"):
            self.do(add_account_case, "sb", "subscription", "t", base_url="https://x")
        anthropic = self.do(add_account_case, "anth", "api", "t", protocol="anthropic-messages",
                            auth_header="x-api-key", secret=SECRET)
        self.assertEqual((anthropic["base_url"], anthropic["priority"], anthropic["models"]), (None, None, []))
        deepseek = self.do(add_account_case, "ds", "api", "t", protocol="anthropic-messages",
                           base_url="https://api.deepseek.com/anthropic")
        self.assertEqual(deepseek["auth_header"], "bearer")

    def test_profile_pin_rules(self):
        self.do(add_account_case, "oa", "api", "t", protocol="openai-chat", base_url="https://x", secret=SECRET,
                models=["gpt-x"])
        with self.assertRaisesRegex(BoardError, "openai-chat"):
            self.do(sc.add_profile, "p", "engineer", "gpt-x", "high", "t", account="oa")
        self.do(add_account_case, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d",
                secret=SECRET, models=["deepseek-chat"])
        with self.assertRaisesRegex(BoardError, "opus"):
            self.do(sc.add_profile, "p", "engineer", "opus", "high", "t", account="ds")
        self.do(sc.add_profile, "p", "engineer", "deepseek-chat", "high", "t", account="ds")
        names = [p["name"] for p in sc.show(self.conn, NOW)["profiles"]]
        self.assertEqual(sorted(names), ["engineer", "engineer-deep", "engineer-low", "p", "quality-control-engineer",
                                         "reviewer", "reviewer-medium"])

    def _oa(self):
        self.do(add_account_case, "oa", "api", "t", protocol="openai-chat", base_url="https://x", secret=SECRET,
                models=["m1"])

    def test_opencode_profile_needs_pin(self):
        with self.assertRaisesRegex(BoardError, "opencode.*must pin an account"):
            self.do(sc.add_profile, "oc", "engineer", "m1", "high", "t", harness="opencode")

    def test_opencode_profile_pinned_openai_account(self):
        self._oa()
        self.do(sc.add_profile, "oc", "engineer", "m1", "high", "t", harness="opencode", account="oa")
        self.assertIn("oc", [p["name"] for p in sc.show(self.conn, NOW)["profiles"]])

    def test_claudecode_cannot_pin_openai_account(self):
        self._oa()
        with self.assertRaisesRegex(BoardError, "cannot use account"):
            self.do(sc.add_profile, "cc", "engineer", "m1", "high", "t", harness="claudecode", account="oa")

    def test_unpinned_model_on_every_subscription(self):
        self.sub("A")
        with self.assertRaisesRegex(BoardError, "A"):
            self.do(sc.add_profile, "x", "engineer", "claude-opus-5-5", "high", "t")
        with self.assertRaisesRegex(BoardError, "engineer"):
            self.do(set_models_case, "A", "t", remove=["sonnet"])

    def test_set_models_fast(self):
        self.sub("A")
        with self.assertRaisesRegex(BoardError, "x"):
            self.do(set_models_case, "A", "t", fast="x")
        self.do(set_models_case, "A", "t", add=["claude-haiku-4-5"], fast="claude-haiku-4-5")
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["fast_model"], "claude-haiku-4-5")
        self.do(set_models_case, "A", "t", remove=["claude-haiku-4-5"])
        shown = sc.show(self.conn, NOW)["accounts"][0]
        self.assertEqual((shown["fast_model"], shown["models"]), (None, ["sonnet", "opus", "haiku"]))

    def test_remove_pinned_account_refused(self):
        self.sub("A")
        self.do(sc.add_profile, "pinned", "engineer", "opus", "high", "t", account="A")
        with self.assertRaisesRegex(BoardError, "pinned"):
            self.do(remove_account_case, "A", "t")
        self.do(sc.edit_profile, "pinned", "t", account=None)
        self.do(remove_account_case, "A", "t")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM account_models").fetchone()[0], 0)

    def test_required_names_free(self):
        # Catches: profile names still locked, or omi-squad left without any engineer or reviewer profile.
        self.do(sc.edit_profile, "engineer", "t", rename="cheap")
        self.do(sc.remove_profile, "engineer-deep", "t")
        self.do(sc.remove_profile, "reviewer", "t")
        self.do(sc.remove_profile, "engineer-low", "t")
        with self.assertRaisesRegex(BoardError, "^omi-squad needs at least one reviewer profile$"):
            self.do(sc.remove_profile, "reviewer-medium", "t")
        with self.assertRaisesRegex(BoardError, "^omi-squad needs at least one engineer profile$"):
            self.do(sc.edit_profile, "cheap", "t", role="reviewer")
        self.assertEqual(sorted(p["name"] for p in sc.show(self.conn, NOW)["profiles"]),
                         ["cheap", "quality-control-engineer", "reviewer-medium"])

    def api(self, name, price_in=None, price_out=None, model="m"):
        prices = {k: v for k, v in (("input", price_in), ("output", price_out)) if v is not None}
        return self.do(add_account_case, name, "api", "t", protocol="anthropic-messages", base_url="https://x",
                       secret=SECRET, prices=prices, models=[model])

    def group(self, role="engineer", level="medium"):
        return [p["name"] for p in sc.show(self.conn, NOW)["profiles"] if (p["role"], p["level"]) == (role, level)]

    def test_default_position_api_by_price(self):
        # Catches: a new profile placed by insertion order, so an expensive API account is tried before a cheaper
        # one or before the subscription.
        self.api("dear", 1, 2); self.api("cheap", 0.27, 1.1); self.api("unknown")
        self.do(sc.add_profile, "p-unknown", "engineer", "m", "low", "t", account="unknown")
        self.do(sc.add_profile, "p-dear", "engineer", "m", "low", "t", account="dear")
        self.do(sc.add_profile, "p-cheap", "engineer", "m", "low", "t", account="cheap")
        self.do(sc.add_profile, "sub2", "engineer", "sonnet", "low", "t")
        self.assertEqual(self.group(), ["engineer", "sub2", "p-cheap", "p-dear", "p-unknown"])
        self.assertEqual([p["position"] for p in sc.show(self.conn, NOW)["profiles"] if p["level"] == "medium"
                          and p["role"] == "engineer"], [1, 2, 3, 4, 5])
        self.do(sc.add_profile, "lowp", "engineer", "m", "low", "t", account="dear", level="low")
        self.assertEqual(self.group(level="low"), ["engineer-low", "lowp"])
        self.do(sc.edit_profile, "p-dear", "t", level="low")   # joins low at its default place
        self.assertEqual(self.group(level="low"), ["engineer-low", "lowp", "p-dear"])
        self.assertEqual(self.group(), ["engineer", "sub2", "p-cheap", "p-unknown"])
        self.assertEqual([p["position"] for p in sc.show(self.conn, NOW)["profiles"] if p["level"] == "medium"
                          and p["role"] == "engineer"], [1, 2, 3, 4])

    def test_move_profile(self):
        # Catches: a move that leaves two profiles on one position or is not in the history.
        for name in ("b", "c"):
            self.do(sc.add_profile, name, "engineer", "sonnet", "low", "t")
        self.assertEqual(self.group(), ["engineer", "b", "c"])
        self.do(sc.move_profile, "c", 1, "t")
        self.assertEqual(self.group(), ["c", "engineer", "b"])
        self.assertEqual([p["position"] for p in sc.show(self.conn, NOW)["profiles"] if p["level"] == "medium"
                          and p["role"] == "engineer"], [1, 2, 3])
        self.assertIn(("c", "position", "3", "1"), [(h["name"], h["field"], h["old"], h["new"])
                                                     for h in sc.show(self.conn, NOW)["history"]])
        self.do(sc.move_profile, "c", 9, "t")
        self.assertEqual(self.group(), ["engineer", "b", "c"])
        for bad in (0, "x", True):
            with self.assertRaisesRegex(BoardError, "position"):
                self.do(sc.move_profile, "c", bad, "t")

    def test_profile_level_checked(self):
        with self.assertRaisesRegex(BoardError, "level 'huge' must be low, medium or high"):
            self.do(sc.add_profile, "x", "engineer", "sonnet", "low", "t", level="huge")

    def test_pick_for_walks_positions(self):
        # Catches: a pinned profile whose account is off stopping the level instead of the next profile running.
        self.sub("A"); self.sub("off")
        self.do(sc.add_profile, "first", "engineer", "opus", "high", "t", account="off")
        self.do(sc.move_profile, "first", 1, "t")
        self.do(edit_account_case, "off", "t", enabled=False)
        picked = sc.pick_for(self.conn, "engineer", "medium", NOW)
        self.assertEqual((picked["profile"], picked["account"], picked["level"], picked["model"]),
                         ("engineer", "A", "medium", "sonnet"))
        reviewer = sc.pick_for(self.conn, "reviewer", "high", NOW)
        self.assertEqual((reviewer["profile"], reviewer["level"]), ("reviewer", "high"))

    def test_pick_for_none_is_quota(self):
        # Catches: no profile of the level running without a quota stop that says why for each profile.
        self.sub("A"); self.sub("off"); self.api("nosecret"); self.api("rest")
        self.do(edit_account_case, "nosecret", "t", secret=None)
        self.do(sc.add_profile, "p-off", "engineer", "opus", "low", "t", account="off", level="low")
        self.do(sc.add_profile, "p-nosecret", "engineer", "m", "low", "t", account="nosecret", level="low")
        self.do(sc.add_profile, "p-rest", "engineer", "m", "low", "t", account="rest", level="low")
        self.do(sc.add_profile, "p-sub", "engineer", "sonnet", "low", "t", level="low")
        self.do(edit_account_case, "off", "t", enabled=False)
        self.do(rest_account_case, "rest", LATER, "limit", "t")
        self.do(rest_account_case, "A", LATER, "limit", "t")
        with self.assertRaises(BoardError) as caught:
            sc.pick_for(self.conn, "engineer", "low", NOW)
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run; engineer-low: no subscription ready"
                         "; p-off: account off"
                         "; p-sub: no subscription ready; p-nosecret: no secret"
                         f"; p-rest: resting until {LATER_STORED}")
        self.do(sc.add_profile, "r-low", "reviewer", "sonnet", "low", "t", level="low")
        with self.assertRaisesRegex(BoardError, "^quota: no reviewer profile of level low can run; r-low: no subscription ready$"):
            sc.pick_for(self.conn, "reviewer", "low", NOW)
        with self.assertRaisesRegex(BoardError, "level"):
            sc.pick_for(self.conn, "engineer", "huge", NOW)

    def test_pick_for_threshold(self):
        # Catches: a pinned subscription over the threshold used while another profile of the level is below it.
        self.sub("A"); self.sub("B")
        self.do(sc.add_profile, "pinned", "engineer", "sonnet", "low", "t", account="A")
        self.do(sc.move_profile, "pinned", 1, "t")
        picked = sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.95})
        self.assertEqual((picked["profile"], picked["account"]), ("engineer", "B"))
        picked = sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.95, "B": 0.97})
        self.assertEqual((picked["profile"], picked["account"]), ("pinned", "A"))   # none below: first that can run
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.5})["profile"], "pinned")

    def _two_profiles(self):
        self.sub("A"); self.sub("B")
        self.do(sc.add_profile, "pa", "engineer", "sonnet", "medium", "t", account="A")
        self.do(sc.move_profile, "pa", 1, "t")
        self.do(sc.add_profile, "pb", "engineer", "sonnet", "medium", "t", account="B")
        self.do(sc.move_profile, "pb", 2, "t")
        self.key = self.do(add_item, "OMI", "task", "t")

    def _run(self, account, at, outcome="done"):
        run = self.do(start_run, self.key, account=account)
        self.conn.execute("UPDATE agent_runs SET created_at=?, outcome=? WHERE id=?", (at, outcome, run))

    def test_account_pick_setting(self):
        self.assertEqual(sc.show(self.conn, NOW)["settings"]["account_pick"], "priority")
        self.do(sc.set_setting, "account_pick", "least_used", "t")
        self.assertEqual(sc.show(self.conn, NOW)["settings"]["account_pick"], "least_used")
        with self.assertRaisesRegex(BoardError, "must be one of priority, least_used, round_robin"):
            sc.set_setting(self.conn, "account_pick", "random", "t")

    def test_pick_for_least_used(self):
        # Catches: least_used still taking the first profile while a later one has a less used account.
        self._two_profiles()
        self.do(sc.set_setting, "account_pick", "least_used", "t")
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.40, "B": 0.10})["account"], "B")
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.95, "B": 0.97})["account"], "A")
        self._run("A", PAST, "running")
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {})["account"], "B")

    def test_pick_for_round_robin(self):
        # Catches: round robin always restarting at the first account.
        self._two_profiles()
        self._run("A", "2026-12-07T01:00:00Z"); self._run("B", "2026-12-07T02:00:00Z")
        self.do(sc.set_setting, "account_pick", "round_robin", "t")
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {})["account"], "A")
        self._run("A", "2026-12-07T03:00:00Z")
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {})["account"], "B")

    def _sub_and_api(self):
        self.key = self.do(add_item, "OMI", "task", "t")
        self.sub("A")
        self.do(add_account_case, "API", "api", "t", protocol="anthropic-messages", auth_header="x-api-key", secret="sk-api-0000", models=["sonnet"])
        self.do(sc.add_profile, "papi", "engineer", "sonnet", "medium", "t", account="API")
        self.do(sc.move_profile, "papi", 1, "t")   # the API profile first: only the mode can put A before it

    def test_modes_prefer_subscriptions_over_api(self):
        # Catches: least_used/round_robin picking an idle API account while a subscription is ready.
        self._sub_and_api()
        for mode in ("least_used", "round_robin"):
            self.do(sc.set_setting, "account_pick", mode, "t")
            self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.10})["account"], "A")
            self._run("A", "2026-12-07T03:00:00Z")
            self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.10})["account"], "A")
        self.do(sc.set_setting, "account_pick", "priority", "t")
        self.assertEqual(sc.pick_for(self.conn, "engineer", "medium", NOW, {"A": 0.10})["account"], "API")

    def test_least_used_counts_running_before_usage(self):
        # Catches: usage deciding before the number of runs in flight.
        self.sub("A"); self.sub("B")
        self.key = self.do(add_item, "OMI", "task", "t")
        self.do(sc.set_setting, "account_pick", "least_used", "t")
        self._run("A", PAST, "running")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 0.30, "B": 0.31})["account"], "B")

    def test_pick_unpinned_follows_mode(self):
        # Catches: a forced unpinned profile ignoring the mode.
        self.sub("A"); self.sub("B")
        self.do(sc.set_setting, "account_pick", "least_used", "t")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 0.6, "B": 0.2})["account"], "B")

    def test_old_draft_board_gets_levels(self):
        # Catches: a dev board that applied an earlier draft of migration 4 failing to open, or its profiles
        # left without a level or position.
        from unittest import mock
        from omi_board.shared.adapters.sqlite import schema
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        root = make_root(tmp.name)
        draft = schema.MIGRATIONS[3].replace("    level TEXT NOT NULL CHECK (level IN ('low','medium','high')),\n", "")
        draft = draft.replace("    position INTEGER NOT NULL,\n", "")
        self.assertNotEqual(draft, schema.MIGRATIONS[3])
        with mock.patch.object(schema, "MIGRATIONS", [*schema.MIGRATIONS[:3], draft]), \
                mock.patch.object(schema, "_LATE_COLUMNS", []):
            conn = open_board(root)
            for name, role in (("engineer", "engineer"), ("engineer-deep", "engineer"), ("reviewer", "reviewer"),
                               ("mine", "engineer")):
                conn.execute("INSERT INTO profiles(name, role, harness, model, effort) VALUES (?,?,?,?,?)",
                             (name, role, "claudecode", "sonnet", "low"))
            conn.close()
        conn = open_board(root)
        self.addCleanup(conn.close)
        self.assertEqual([(p["name"], p["level"], p["position"]) for p in sc.show(conn, NOW)["profiles"]
                          if p["role"] != "quality-control-engineer"],
                         [("engineer-deep", "high", 1), ("reviewer", "high", 1), ("engineer", "medium", 1),
                          ("mine", "medium", 2)])

    def test_account_rename_moves_run_history(self):
        # Catches: runs of a renamed account left under a name no account has any more.
        self.sub("A"); self.sub("C")
        key = self.do(add_item, "OMI", "task", "t")
        for account in ("A", "A", "C"):
            self.do(start_run, key, account=account)
        self.do(edit_account_case, "A", "t", rename="B")
        self.assertEqual([r[0] for r in self.conn.execute("SELECT account FROM agent_runs ORDER BY id")],
                         ["B", "B", "C"])

    def test_secret_cleaned_and_header_safe(self):
        # Catches: a BOM or CRLF from a Windows pipe stored in the secret, or a secret no HTTP header can carry.
        self.do(add_account_case, "A", "subscription", "t", secret="\ufefftok\r\n")
        self.assertEqual(self.do(secret_of_case, "A"), "tok")
        for write in (lambda: add_account_case(accounts_ports(self.conn), "B", "subscription", "t", secret="tok\u2028x"),
                      lambda: edit_account_case(accounts_ports(self.conn), "A", "t", secret="tok\u2028x")):
            with self.assertRaisesRegex(BoardError, "^secret has a character that cannot go in an HTTP header$"):
                with transaction(self.conn):
                    write()
        self.assertEqual(self.do(secret_of_case, "A"), "tok")

    def test_pinned_disabled_is_quota(self):
        # Catches: a turned-off pinned account stopping omi-squad as an error instead of a quota stop.
        self.sub("A")
        self.do(sc.add_profile, "pinned", "engineer", "opus", "high", "t", account="A")
        self.do(edit_account_case, "A", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "^quota: account 'A' pinned by profile pinned is turned off$"):
            sc.pick(self.conn, "pinned", NOW)
        self.do(edit_account_case, "A", "t", enabled=True, secret=None)
        with self.assertRaisesRegex(BoardError, "^account 'A' pinned by profile pinned has no secret$"):
            sc.pick(self.conn, "pinned", NOW)

    def test_move_account_renumbers(self):
        for name in ("A", "B", "C"):
            self.sub(name)
        with self.assertRaisesRegex(BoardError, "priority"):   # isdigit() but not int(): no ValueError
            self.do(move_account_case, "C", "²", "t")
        self.do(move_account_case, "C", 1, "t")
        self.assertEqual([(a["name"], a["priority"]) for a in sc.show(self.conn, NOW)["accounts"]],
                         [("C", 1), ("A", 2), ("B", 3)])

    def test_pick_order_and_resting(self):
        self.sub("A"); self.sub("B")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW)["account"], "A")
        self.do(rest_account_case, "A", LATER, "limit", "t")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW)["account"], "B")
        self.do(rest_account_case, "A", PAST, "limit", "t")
        picked = sc.pick(self.conn, "engineer", NOW)
        self.assertEqual(picked["account"], "A")
        self.assertEqual({k: picked[k] for k in ("profile", "role", "harness", "model", "effort", "kind")},
                         {"profile": "engineer", "role": "engineer", "harness": "claudecode", "model": "sonnet",
                          "effort": "medium", "kind": "subscription"})
        self.do(rest_account_case, "A", LATEST, "limit", "t")
        self.do(rest_account_case, "B", LATER, "limit", "t")
        with self.assertRaisesRegex(BoardError, f"quota: every subscription resting until {LATER_STORED}"):
            sc.pick(self.conn, "engineer", NOW)

    def test_rest_until_normalised(self):
        # Catches: "+00:00" or fractional-second times compared as text against a "Z" now giving the wrong order.
        self.sub("A"); self.sub("B")
        self.do(rest_account_case, "A", "2026-12-07T14:00:00+02:00", "limit", "t")   # 12:00 UTC
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["resting_until"], LATER_STORED)
        self.do(rest_account_case, "A", "2026-12-07T10:00:00.500Z", "limit", "t")
        self.assertEqual(sc.pick(self.conn, "engineer", "2026-12-07T10:00:00Z")["account"], "B")   # still resting
        self.assertEqual(sc.pick(self.conn, "engineer", "2026-12-07T10:00:00.600+00:00")["account"], "A")
        for bad in ("2026-12-07T12:00:00", "tomorrow"):
            with self.assertRaisesRegex(BoardError, "time"):
                self.do(rest_account_case, "A", bad, "limit", "t")
        self.do(rest_account_case, "A", None, None, "t")   # clears
        self.assertIsNone(sc.show(self.conn, NOW)["accounts"][0]["resting_until"])

    def test_pick_threshold(self):
        self.sub("A"); self.sub("B")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 0.95})["account"], "B")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 0.95, "B": 0.97})["account"], "A")
        self.do(sc.set_setting, "quota_threshold", 100, "t")
        self.assertEqual(sc.pick(self.conn, "engineer", NOW, {"A": 1.0})["account"], "A")

    def test_pick_without_accounts_is_quota(self):
        self.turn_on_defaults()
        with self.assertRaisesRegex(BoardError, "^quota:"):
            sc.pick(self.conn, "engineer", NOW)

    def test_pinned_api_only_by_its_profile(self):
        self.do(add_account_case, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d",
                secret=SECRET, models=["deepseek-chat"], )
        self.do(set_models_case, "ds", "t", fast="deepseek-chat")
        self.do(sc.add_profile, "cheap", "engineer", "deepseek-chat", "high", "t", account="ds")
        self.turn_on_defaults()
        with self.assertRaisesRegex(BoardError, "^quota:"):
            sc.pick(self.conn, "engineer", NOW)
        picked = sc.pick(self.conn, "cheap", NOW)
        self.assertEqual((picked["account"], picked["protocol"], picked["auth_header"], picked["base_url"],
                          picked["fast_model"]), ("ds", "anthropic-messages", "bearer", "https://d", "deepseek-chat"))
        self.do(rest_account_case, "ds", LATER, "limit", "t")
        with self.assertRaisesRegex(BoardError, f"quota: ds resting until {LATER_STORED}"):
            sc.pick(self.conn, "cheap", NOW)

    def test_newer_board_squad_config_refuses_to_open(self):
        # Catches: reading squad config off a newer board crashing on an unknown role instead of refusing at open.
        from omi_board.shared.adapters.sqlite import schema
        self.conn.close()
        newer = len(schema.MIGRATIONS) + 1
        raw = sqlite3.connect(Path(self._tmp.name) / ".omi/board/board.db")
        raw.execute("INSERT INTO schema_version(version) VALUES (?)", (newer,))
        raw.commit(); raw.close()
        with self.assertRaisesRegex(RootError, rf"board\.db is at schema v{newer}, this omi-board knows v{len(schema.MIGRATIONS)}: update omi-board"):
            open_board(Path(self._tmp.name))


if __name__ == "__main__":
    unittest.main()
