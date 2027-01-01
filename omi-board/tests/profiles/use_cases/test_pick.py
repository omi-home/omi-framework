"""omi_board.profiles.use_cases.pick: the account a run uses, pinned or by role + level."""
import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from helpers import make_root

from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.edit_account import edit_account
from omi_board.accounts.use_cases.rest_account import rest_account
from omi_board.accounts.use_cases.set_models import set_models
from omi_board.entry.wiring import accounts_ports, items_ports, profiles_ports, runs_ports, settings_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.profiles.use_cases.add_profile import add_profile
from omi_board.profiles.use_cases.edit_profile import edit_profile
from omi_board.profiles.use_cases.move_profile import move_profile
from omi_board.profiles.use_cases.pick import pick, pick_for
from omi_board.profiles.use_cases.remove_profile import remove_profile
from omi_board.runs.use_cases.record_run import start_run
from omi_board.settings.use_cases.set_setting import set_setting
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError
from omi_board.shared.domain.stamps import stamp

NOW = "2026-12-07T10:00:00Z"
PAST = "2026-12-07T09:00:00Z"
LATER = "2026-12-07T12:00:00Z"
LATEST = "2026-12-07T15:00:00Z"
LATER_STORED = "2026-12-07T12:00:00.000Z"
LATEST_STORED = "2026-12-07T15:00:00.000Z"
SECRET = "sk-abc12345"
OFF_HOURS = "mon 08:00-11:00"


def local_stamp(hour, minute=0):
    return stamp(datetime(2027, 1, 4, hour, minute).astimezone())


class Pick(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        self.p = profiles_ports(self.conn)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, port_fn, *args, **kwargs):
        with transaction(self.conn):
            return fn(port_fn(self.conn), *args, **kwargs)

    def profiles(self, fn, *args, **kwargs):
        return self.do(fn, profiles_ports, *args, **kwargs)

    def accounts(self, fn, *args, **kwargs):
        return self.do(fn, accounts_ports, *args, **kwargs)

    def settings(self, fn, *args, **kwargs):
        return self.do(fn, settings_ports, *args, **kwargs)

    def sub(self, name, **kwargs):
        kwargs.setdefault("models", ["sonnet", "opus", "haiku"])
        self.turn_on_defaults()
        return self.accounts(add_account, name, "subscription", "t", secret=f"tok-{name}-0000", **kwargs)

    def turn_on_defaults(self):
        with transaction(self.conn):
            for profile in list(self.p.profiles.all_profiles()):
                if profile["name"] in ("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
                    edit_profile(self.p, profile["name"], "t", enabled=True)

    def api(self, name, price_in=None, price_out=None, model="m"):
        prices = {k: v for k, v in (("input", price_in), ("output", price_out)) if v is not None}
        return self.accounts(add_account, name, "api", "t", protocol="anthropic-messages", base_url="https://x",
                             secret=SECRET, prices=prices, models=[model])

    def two_medium(self):
        self.sub("s")
        self.profiles(add_profile, "engineer2", "engineer", "sonnet", "medium", "t", level="medium")

    def _two_profiles(self):
        self.sub("A")
        self.sub("B")
        self.profiles(add_profile, "pa", "engineer", "sonnet", "medium", "t", account="A")
        self.profiles(move_profile, "pa", 1, "t")
        self.profiles(add_profile, "pb", "engineer", "sonnet", "medium", "t", account="B")
        self.profiles(move_profile, "pb", 2, "t")
        with transaction(self.conn):
            self.key = add_item(items_ports(self.conn), "OMI", "task", "t")

    def _run(self, account, at, outcome="done"):
        with transaction(self.conn):
            run = start_run(runs_ports(self.conn), self.key, account=account)
        self.conn.execute("UPDATE agent_runs SET created_at=?, outcome=? WHERE id=?", (at, outcome, run))

    def test_pick_skips_profile_that_is_off(self):
        self.two_medium()
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW)["profile"], "engineer")
        self.profiles(edit_profile, "engineer", "t", enabled=False)
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW)["profile"], "engineer2")

    def test_pick_for_skips_excluded_profile(self):
        # Catches: a profile that failed on a gateway credential error picked again in the same step (OMI-425).
        self.two_medium()
        picked = pick_for(self.p, "engineer", "medium", NOW, exclude=frozenset({"engineer"}))
        self.assertEqual((picked["profile"], picked["account"]), ("engineer2", "s"))

    def test_pick_for_all_excluded_is_quota(self):
        # Catches: every profile of the level skipped in this step still handed out, or a quota stop not saying why.
        self.two_medium()
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "medium", NOW, exclude=frozenset({"engineer", "engineer2"}))
        self.assertTrue(str(caught.exception).startswith("quota:"))
        self.assertIn("engineer2: skipped in this step", str(caught.exception))

    def test_pick_puts_low_accounts_last(self):
        # Catches: an unpinned forced pick ignoring `low` and handing out an account at its minimum balance.
        self.sub("A")
        self.sub("B")
        self.assertEqual(pick(self.p, "engineer", NOW)["account"], "A")
        self.assertEqual(pick(self.p, "engineer", NOW, low={"A"})["account"], "B")

    def test_pick_forced_off_profile_refused(self):
        self.sub("s")
        self.profiles(edit_profile, "engineer", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "profile engineer is off"):
            pick(self.p, "engineer", NOW)

    def test_pick_for_unknown_profile_and_bad_role_level(self):
        self.sub("s")
        with self.assertRaisesRegex(BoardError, "unknown profile 'nope'"):
            pick(self.p, "nope", NOW)
        with self.assertRaisesRegex(BoardError, "role 'boss' must be one of"):
            pick_for(self.p, "boss", "medium", NOW)
        with self.assertRaisesRegex(BoardError, "level 'huge' must be low, medium or high"):
            pick_for(self.p, "engineer", "huge", NOW)

    def test_last_profile_may_be_turned_off(self):
        self.sub("s")
        shown = self.profiles(edit_profile, "engineer", "t", enabled=False)
        self.assertFalse(shown["enabled"])
        with self.assertRaisesRegex(BoardError, "no engineer profile of level medium can run"):
            pick_for(self.p, "engineer", "medium", NOW)

    def test_all_profiles_of_a_level_off_named_in_error(self):
        self.sub("s")
        self.profiles(add_profile, "reviewer2", "reviewer", "opus", "high", "t", level="high")
        for name in ("reviewer", "reviewer2"):
            self.profiles(edit_profile, name, "t", enabled=False)
        with self.assertRaises(BoardError) as cm:
            pick_for(self.p, "reviewer", "high", NOW)
        for name in ("reviewer", "reviewer2"):
            self.assertIn(f"; {name}: off", str(cm.exception))

    def test_pick_for_walks_positions(self):
        # Catches: a pinned profile whose account is off stopping the level instead of the next profile running.
        self.sub("A")
        self.sub("off")
        self.profiles(add_profile, "first", "engineer", "opus", "high", "t", account="off")
        self.profiles(move_profile, "first", 1, "t")
        self.accounts(edit_account, "off", "t", enabled=False)
        picked = pick_for(self.p, "engineer", "medium", NOW)
        self.assertEqual((picked["profile"], picked["account"], picked["level"], picked["model"]),
                         ("engineer", "A", "medium", "sonnet"))
        reviewer = pick_for(self.p, "reviewer", "high", NOW)
        self.assertEqual((reviewer["profile"], reviewer["level"]), ("reviewer", "high"))

    def test_pick_for_none_is_quota(self):
        # Catches: no profile of the level running without a quota stop that says why for each profile.
        self.sub("A")
        self.sub("off")
        self.api("nosecret")
        self.api("rest")
        self.accounts(edit_account, "nosecret", "t", secret=None)
        self.profiles(add_profile, "p-off", "engineer", "opus", "low", "t", account="off", level="low")
        self.profiles(add_profile, "p-nosecret", "engineer", "m", "low", "t", account="nosecret", level="low")
        self.profiles(add_profile, "p-rest", "engineer", "m", "low", "t", account="rest", level="low")
        self.profiles(add_profile, "p-sub", "engineer", "sonnet", "low", "t", level="low")
        self.accounts(edit_account, "off", "t", enabled=False)
        self.accounts(rest_account, "rest", LATER, "limit", "t")
        self.accounts(rest_account, "A", LATER, "limit", "t")
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", NOW)
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run"
                         f"; engineer-low: resting until {LATER_STORED}; p-off: account off"
                         f"; p-sub: resting until {LATER_STORED}; p-nosecret: no secret"
                         f"; p-rest: resting until {LATER_STORED}")
        self.profiles(add_profile, "r-low", "reviewer", "sonnet", "low", "t", level="low")
        with self.assertRaisesRegex(BoardError, f"^quota: no reviewer profile of level low can run; r-low: resting until {LATER_STORED}$"):
            pick_for(self.p, "reviewer", "low", NOW)

    def test_pick_for_unpinned_with_every_subscription_resting_says_until_when(self):
        # Catches: an unpinned profile whose subscriptions all rest reported as "no subscription ready", which
        # squad reads as nothing to wait for and parks the task as infra after a credential skip (OMI-425).
        self.sub("A")
        self.sub("B")
        self.accounts(rest_account, "A", LATEST, "limit", "t")
        self.accounts(rest_account, "B", LATER, "limit", "t")
        with self.assertRaisesRegex(BoardError, f"; engineer: resting until {LATER_STORED}(;|$)"):
            pick_for(self.p, "engineer", "medium", NOW)
        self.accounts(edit_account, "A", "t", secret=None)
        self.accounts(edit_account, "B", "t", secret=None)
        with self.assertRaisesRegex(BoardError, "; engineer: no subscription ready(;|$)"):
            pick_for(self.p, "engineer", "medium", NOW)

    def test_pick_for_threshold(self):
        # Catches: a pinned subscription over the threshold used while another profile of the level is below it.
        self.sub("A")
        self.sub("B")
        self.profiles(add_profile, "pinned", "engineer", "sonnet", "low", "t", account="A")
        self.profiles(move_profile, "pinned", 1, "t")
        picked = pick_for(self.p, "engineer", "medium", NOW, {"A": 0.95})
        self.assertEqual((picked["profile"], picked["account"]), ("engineer", "B"))
        picked = pick_for(self.p, "engineer", "medium", NOW, {"A": 0.95, "B": 0.97})
        self.assertEqual((picked["profile"], picked["account"]), ("pinned", "A"))   # none below: first that can run
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {"A": 0.5})["profile"], "pinned")

    def test_pick_for_least_used(self):
        # Catches: least_used still taking the first profile while a later one has a less used account.
        self._two_profiles()
        self.settings(set_setting, "account_pick", "least_used", "t")
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {"A": 0.40, "B": 0.10})["account"], "B")
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {"A": 0.95, "B": 0.97})["account"], "A")
        self._run("A", PAST, "running")
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {})["account"], "B")

    def test_pick_for_round_robin(self):
        # Catches: round robin always restarting at the first account.
        self._two_profiles()
        self._run("A", "2026-12-07T01:00:00Z")
        self._run("B", "2026-12-07T02:00:00Z")
        self.settings(set_setting, "account_pick", "round_robin", "t")
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {})["account"], "A")
        self._run("A", "2026-12-07T03:00:00Z")
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {})["account"], "B")

    def test_modes_prefer_subscriptions_over_api(self):
        # Catches: least_used/round_robin picking an idle API account while a subscription is ready.
        with transaction(self.conn):
            self.key = add_item(items_ports(self.conn), "OMI", "task", "t")
        self.sub("A")
        self.accounts(add_account, "API", "api", "t", protocol="anthropic-messages", auth_header="x-api-key",
                      secret="sk-api-0000", models=["sonnet"])
        self.profiles(add_profile, "papi", "engineer", "sonnet", "medium", "t", account="API")
        self.profiles(move_profile, "papi", 1, "t")   # the API profile first: only the mode can put A before it
        for mode in ("least_used", "round_robin"):
            self.settings(set_setting, "account_pick", mode, "t")
            self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {"A": 0.10})["account"], "A")
            self._run("A", "2026-12-07T03:00:00Z")
            self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {"A": 0.10})["account"], "A")
        self.settings(set_setting, "account_pick", "priority", "t")
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, {"A": 0.10})["account"], "API")

    def test_least_used_counts_running_before_usage(self):
        # Catches: usage deciding before the number of runs in flight.
        self.sub("A")
        self.sub("B")
        with transaction(self.conn):
            self.key = add_item(items_ports(self.conn), "OMI", "task", "t")
        self.settings(set_setting, "account_pick", "least_used", "t")
        self._run("A", PAST, "running")
        self.assertEqual(pick(self.p, "engineer", NOW, {"A": 0.30, "B": 0.31})["account"], "B")

    def test_pick_unpinned_follows_mode(self):
        # Catches: a forced unpinned profile ignoring the mode.
        self.sub("A")
        self.sub("B")
        self.settings(set_setting, "account_pick", "least_used", "t")
        self.assertEqual(pick(self.p, "engineer", NOW, {"A": 0.6, "B": 0.2})["account"], "B")

    def test_pinned_disabled_is_quota(self):
        # Catches: a turned-off pinned account stopping omi-squad as an error instead of a quota stop.
        self.sub("A")
        self.profiles(add_profile, "pinned", "engineer", "opus", "high", "t", account="A")
        self.accounts(edit_account, "A", "t", enabled=False)
        with self.assertRaisesRegex(BoardError, "^quota: account 'A' pinned by profile pinned is turned off$"):
            pick(self.p, "pinned", NOW)
        self.accounts(edit_account, "A", "t", enabled=True, secret=None)
        with self.assertRaisesRegex(BoardError, "^account 'A' pinned by profile pinned has no secret$"):
            pick(self.p, "pinned", NOW)

    def test_pick_order_and_resting(self):
        self.sub("A")
        self.sub("B")
        self.assertEqual(pick(self.p, "engineer", NOW)["account"], "A")
        self.accounts(rest_account, "A", LATER, "limit", "t")
        self.assertEqual(pick(self.p, "engineer", NOW)["account"], "B")
        self.accounts(rest_account, "A", PAST, "limit", "t")
        picked = pick(self.p, "engineer", NOW)
        self.assertEqual(picked["account"], "A")
        self.assertEqual({k: picked[k] for k in ("profile", "role", "harness", "model", "effort", "kind")},
                         {"profile": "engineer", "role": "engineer", "harness": "claudecode", "model": "sonnet",
                          "effort": "medium", "kind": "subscription"})
        self.accounts(rest_account, "A", LATEST, "limit", "t")
        self.accounts(rest_account, "B", LATER, "limit", "t")
        with self.assertRaisesRegex(BoardError, f"quota: every subscription resting until {LATER_STORED}"):
            pick(self.p, "engineer", NOW)

    def test_rest_until_normalised(self):
        # Catches: "+00:00" or fractional-second times compared as text against a "Z" now giving the wrong order.
        self.sub("A")
        self.sub("B")
        from omi_board.entry.wiring import settings_ports as sp
        from omi_board.settings.use_cases.show import show
        self.accounts(rest_account, "A", "2026-12-07T14:00:00+02:00", "limit", "t")   # 12:00 UTC
        self.assertEqual(show(sp(self.conn), NOW)["accounts"][0]["resting_until"], LATER_STORED)
        self.accounts(rest_account, "A", "2026-12-07T10:00:00.500Z", "limit", "t")
        self.assertEqual(pick(self.p, "engineer", "2026-12-07T10:00:00Z")["account"], "B")   # still resting
        self.assertEqual(pick(self.p, "engineer", "2026-12-07T10:00:00.600+00:00")["account"], "A")
        for bad in ("2026-12-07T12:00:00", "tomorrow"):
            with self.assertRaisesRegex(BoardError, "time"):
                self.accounts(rest_account, "A", bad, "limit", "t")
        self.accounts(rest_account, "A", None, None, "t")   # clears
        self.assertIsNone(show(sp(self.conn), NOW)["accounts"][0]["resting_until"])

    def test_pick_threshold(self):
        self.sub("A")
        self.sub("B")
        self.assertEqual(pick(self.p, "engineer", NOW, {"A": 0.95})["account"], "B")
        self.assertEqual(pick(self.p, "engineer", NOW, {"A": 0.95, "B": 0.97})["account"], "A")
        self.settings(set_setting, "quota_threshold", 100, "t")
        self.assertEqual(pick(self.p, "engineer", NOW, {"A": 1.0})["account"], "A")

    def test_full_subscription_is_passed_by(self):
        # Catches: a subscription at the threshold handed out when another can run.
        self.sub("A")
        self.sub("B")
        full = {"A": LATER_STORED}
        self.assertEqual(pick(self.p, "engineer", NOW, full=full)["account"], "B")
        self.assertEqual(pick_for(self.p, "engineer", "medium", NOW, full=full)["account"], "B")

    def test_only_full_subscription_is_quota(self):
        # Catches: the quota stop losing why the only subscription cannot run.
        self.sub("A")
        with self.assertRaises(BoardError) as caught:
            pick(self.p, "engineer", NOW, full={"A": LATER_STORED})
        self.assertEqual(str(caught.exception),
                         f"quota: every subscription over the quota threshold, resting until {LATER_STORED}")

    def test_pinned_full_subscription_says_why(self):
        # Catches: a pinned full subscription reported as if it hit its own limit, or an own rest hidden.
        self.sub("A")
        self.profiles(add_profile, "pinned", "engineer", "sonnet", "medium", "t", account="A")
        with self.assertRaises(BoardError) as caught:
            pick(self.p, "pinned", NOW, full={"A": LATER_STORED})
        self.assertEqual(str(caught.exception),
                         f"quota: A over the quota threshold, resting until {LATER_STORED}")
        self.accounts(rest_account, "A", LATEST, "limit", "t")
        with self.assertRaises(BoardError) as caught:
            pick(self.p, "pinned", NOW, full={"A": LATER_STORED})
        self.assertEqual(str(caught.exception), f"quota: A resting until {LATEST_STORED}")

    def test_pick_for_full_subscription_says_why(self):
        # Catches: pick_for dropping the threshold reason of a pinned or unpinned profile.
        self.sub("A")
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "medium", NOW, full={"A": LATER_STORED})
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level medium can run"
                         f"; engineer: over the quota threshold, resting until {LATER_STORED}")
        self.profiles(add_profile, "pinned", "engineer", "sonnet", "medium", "t", account="A")
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "medium", NOW, exclude=frozenset({"engineer"}),
                     full={"A": LATER_STORED})
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level medium can run; engineer: skipped in this step"
                         f"; pinned: over the quota threshold, resting until {LATER_STORED}")

    def test_the_subscription_free_first_gives_the_reason(self):
        # Catches: the later stop's reason used when another subscription is free first.
        self.sub("A")
        self.sub("B")
        self.accounts(rest_account, "A", LATER, "limit", "t")
        with self.assertRaises(BoardError) as caught:
            pick(self.p, "engineer", NOW, full={"B": LATEST_STORED})
        self.assertEqual(str(caught.exception), f"quota: every subscription resting until {LATER_STORED}")
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "medium", NOW, full={"B": LATEST_STORED})
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level medium can run"
                         f"; engineer: resting until {LATER_STORED}")
        self.accounts(rest_account, "A", LATEST, "limit", "t")
        with self.assertRaises(BoardError) as caught:
            pick(self.p, "engineer", NOW, full={"B": LATER_STORED})
        self.assertEqual(str(caught.exception),
                         f"quota: every subscription over the quota threshold, resting until {LATER_STORED}")
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "medium", NOW, full={"B": LATER_STORED})
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level medium can run"
                         f"; engineer: over the quota threshold, resting until {LATER_STORED}")

    def test_pick_without_accounts_is_quota(self):
        self.turn_on_defaults()
        with self.assertRaisesRegex(BoardError, "^quota:"):
            pick(self.p, "engineer", NOW)

    def test_pinned_api_only_by_its_profile(self):
        self.accounts(add_account, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d",
                      secret=SECRET, models=["deepseek-chat"])
        self.accounts(set_models, "ds", "t", fast="deepseek-chat")
        self.profiles(add_profile, "cheap", "engineer", "deepseek-chat", "high", "t", account="ds")
        self.turn_on_defaults()
        with self.assertRaisesRegex(BoardError, "^quota:"):
            pick(self.p, "engineer", NOW)
        picked = pick(self.p, "cheap", NOW)
        self.assertEqual((picked["account"], picked["protocol"], picked["auth_header"], picked["base_url"],
                          picked["fast_model"]), ("ds", "anthropic-messages", "bearer", "https://d", "deepseek-chat"))
        self.accounts(rest_account, "ds", LATER, "limit", "t")
        with self.assertRaisesRegex(BoardError, f"quota: ds resting until {LATER_STORED}"):
            pick(self.p, "cheap", NOW)

    def test_remove_pinned_account_refused(self):
        from omi_board.accounts.use_cases.remove_account import remove_account
        self.sub("A")
        self.profiles(add_profile, "pinned", "engineer", "opus", "high", "t", account="A")
        with self.assertRaisesRegex(BoardError, "pinned"):
            self.accounts(remove_account, "A", "t")
        self.profiles(edit_profile, "pinned", "t", account=None)
        self.accounts(remove_account, "A", "t")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM account_models").fetchone()[0], 0)

    def test_old_draft_board_gets_levels(self):
        # Catches: a dev board that applied an earlier draft of migration 4 failing to open, or its profiles
        # left without a level or position.
        from unittest import mock
        from omi_board.shared.adapters.sqlite import schema
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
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
        from omi_board.settings.use_cases.show import show
        self.assertEqual([(x["name"], x["level"], x["position"]) for x in show(settings_ports(conn), NOW)["profiles"]
                          if x["role"] != "quality-control-engineer"],
                         [("engineer-deep", "high", 1), ("reviewer", "high", 1), ("engineer", "medium", 1),
                          ("mine", "medium", 2)])

    def _two_api(self):
        self.api("huy")
        self.api("other")
        for a in ("huy", "other"):
            self.accounts(edit_account, a, "t", enabled=True)
        self.turn_on_defaults()
        self.profiles(add_profile, "p1", "engineer", "m", "low", "t", account="huy", level="low")
        self.profiles(move_profile, "p1", 1, "t")
        self.profiles(add_profile, "p2", "engineer", "m", "low", "t", account="other", level="low")
        self.profiles(edit_profile, "engineer-low", "t", enabled=False)

    def test_low_account_goes_last(self):
        # Catches: a profile on an account at its minimum balance picked ahead of one that is fine.
        self._two_api()
        self.assertEqual(pick_for(self.p, "engineer", "low", NOW, low={"huy"})["profile"], "p2")
        self.assertEqual(pick_for(self.p, "engineer", "low", NOW, low=None)["profile"], "p1")
        self.accounts(edit_account, "other", "t", enabled=False)
        self.assertEqual(pick_for(self.p, "engineer", "low", NOW, low={"huy"})["profile"], "p1")

    def test_pick_for_passes_by_off_hours_until_they_end(self):
        # Catches: a profile inside its off hours taking new work, or still passed by after they end.
        self.sub("A")
        self.sub("B")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "sonnet", "low", "t", account="A", level="low", off_hours=OFF_HOURS)
        self.profiles(move_profile, "a", 1, "t")
        self.profiles(add_profile, "b", "engineer", "sonnet", "low", "t", account="B", level="low")
        self.profiles(move_profile, "b", 2, "t")
        now, later = local_stamp(9), local_stamp(11, 1)
        self.assertEqual(pick_for(self.p, "engineer", "low", now)["profile"], "b")
        self.assertEqual(pick_for(self.p, "engineer", "low", later)["profile"], "a")
        self.profiles(edit_profile, "a", "t", off_hours=None)
        self.assertEqual(pick_for(self.p, "engineer", "low", now)["profile"], "a")

    def test_pick_for_off_hours_beat_lower_usage_and_least_used(self):
        # Catches: quota use or account_pick handing the task back to a profile inside its off hours.
        self._two_profiles()
        self.profiles(edit_profile, "engineer", "t", enabled=False)
        self.profiles(edit_profile, "pa", "t", off_hours=OFF_HOURS)
        now = local_stamp(9)
        self.settings(set_setting, "quota_threshold", 20, "t")
        self.assertEqual(pick_for(self.p, "engineer", "medium", now, {"A": 0.10, "B": 0.30})["profile"], "pb")
        self.settings(set_setting, "account_pick", "least_used", "t")
        self.assertEqual(pick_for(self.p, "engineer", "medium", now, {"A": 0.10, "B": 0.30})["profile"], "pb")
        self.profiles(edit_profile, "pa", "t", off_hours=None)
        self.assertEqual(pick_for(self.p, "engineer", "medium", now, {"A": 0.10, "B": 0.30})["profile"], "pa")

    def test_pick_for_only_profile_in_off_hours_names_until(self):
        # Catches: a quota stop that does not say which profile is off and when it is back.
        self.sub("A")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "sonnet", "low", "t", level="low", off_hours=OFF_HOURS)
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", local_stamp(9))
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run; a: off hours until 11:00")

    def test_pick_for_off_hours_reason_before_resting_account(self):
        # Catches: the off-hours reason being replaced by another profile's account reason, or ordered after it.
        self.sub("A")
        self.api("rest")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "sonnet", "low", "t", level="low", off_hours=OFF_HOURS)
        self.profiles(move_profile, "a", 1, "t")
        self.profiles(add_profile, "b", "engineer", "m", "low", "t", account="rest", level="low")
        self.profiles(move_profile, "b", 2, "t")
        self.accounts(rest_account, "rest", local_stamp(12), "limit", "t")
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", local_stamp(9))
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run; a: off hours until 11:00"
                         f"; b: resting until {local_stamp(12)}")

    def test_pick_for_exclude_and_off_beat_off_hours(self):
        # Catches: skipped/off replacing the off-hours reason, or off hours replacing skipped/off.
        self.sub("A")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "sonnet", "low", "t", level="low", off_hours=OFF_HOURS)
        now = local_stamp(9)
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", now, exclude=frozenset({"a"}))
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run; a: skipped in this step")
        self.profiles(edit_profile, "a", "t", enabled=False)
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", now)
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run; a: off")

    def test_pick_for_pinned_account_reasons_beat_off_hours(self):
        # Catches: off hours hiding why a pinned profile's account cannot run.
        self.sub("A")
        self.api("off")
        self.api("nosecret")
        self.api("rest")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "m", "low", "t", account="off", level="low", off_hours=OFF_HOURS)
        now = local_stamp(9)
        self.accounts(edit_account, "off", "t", enabled=False)
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", now)
        self.assertEqual(str(caught.exception), "quota: no engineer profile of level low can run; a: account off")
        self.accounts(edit_account, "off", "t", enabled=True)
        self.profiles(edit_profile, "a", "t", account="nosecret")
        self.accounts(edit_account, "nosecret", "t", secret=None)
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", now)
        self.assertEqual(str(caught.exception), "quota: no engineer profile of level low can run; a: no secret")
        self.profiles(edit_profile, "a", "t", account="rest")
        self.accounts(rest_account, "rest", local_stamp(12), "limit", "t")
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", now)
        self.assertEqual(str(caught.exception),
                         f"quota: no engineer profile of level low can run; a: resting until {local_stamp(12)}")

    def test_pick_for_no_subscription_ready_beats_off_hours(self):
        # Catches: off hours reporting for an unpinned profile with no ready subscription.
        self.sub("A")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "sonnet", "low", "t", level="low", off_hours=OFF_HOURS)
        self.accounts(edit_account, "A", "t", secret=None)
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "engineer", "low", local_stamp(9))
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run; a: no subscription ready")

    def test_pick_for_passes_by_reviewer_in_off_hours(self):
        # Catches: off hours skipped only for engineers.
        self.sub("A")
        self.profiles(edit_profile, "reviewer", "t", off_hours=OFF_HOURS)
        now, later = local_stamp(9), local_stamp(11, 1)
        with self.assertRaises(BoardError) as caught:
            pick_for(self.p, "reviewer", "high", now)
        self.assertEqual(str(caught.exception),
                         "quota: no reviewer profile of level high can run; reviewer: off hours until 11:00")
        self.profiles(add_profile, "reviewer2", "reviewer", "opus", "high", "t", level="high")
        self.assertEqual(pick_for(self.p, "reviewer", "high", now)["profile"], "reviewer2")
        self.assertEqual(pick_for(self.p, "reviewer", "high", later)["profile"], "reviewer")

    @unittest.skipUnless(hasattr(time, "tzset"), "no time.tzset on Windows")
    def test_pick_for_off_hours_follows_local_zone(self):
        # Catches: off hours judged in UTC instead of the computer's local time.
        self.sub("A")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "sonnet", "low", "t", level="low", off_hours=OFF_HOURS)
        with mock.patch.dict(os.environ, {"TZ": "XXX-7"}):
            time.tzset()
            self.addCleanup(time.tzset)
            with self.assertRaises(BoardError) as caught:
                pick_for(self.p, "engineer", "low", "2027-01-04T02:00:00Z")
        self.assertEqual(str(caught.exception),
                         "quota: no engineer profile of level low can run; a: off hours until 11:00")

    def test_pick_ignores_off_hours(self):
        # Catches: a fix round or `run --profile` refusing a profile inside its off hours.
        self.sub("A")
        self.profiles(remove_profile, "engineer-low", "t")
        self.profiles(add_profile, "a", "engineer", "sonnet", "low", "t", level="low", off_hours=OFF_HOURS)
        picked = pick(self.p, "a", local_stamp(9))
        self.assertEqual((picked["profile"], picked["account"]), ("a", "A"))


if __name__ == "__main__":
    unittest.main()
