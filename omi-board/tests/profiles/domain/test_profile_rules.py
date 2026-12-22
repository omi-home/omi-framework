"""omi_board.profiles.domain.profile_rules: a profile's own shape and its order."""
import unittest

from omi_board.profiles.domain.profile_rules import check_profile, check_profile_shape, check_profiles, profile_order
from omi_board.shared.domain.errors import BoardError

BASE = {"name": "p", "role": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
        "account": None, "level": "medium", "position": 1, "enabled": False}


class ProfileRules(unittest.TestCase):
    def test_profile_order_levels_then_roles_then_position(self):
        # Catches: a high reviewer sorting before a medium engineer, or position ignored.
        profiles = [{**BASE, "name": "rev", "role": "reviewer", "level": "high"},
                    {**BASE, "name": "eng", "level": "medium"},
                    {**BASE, "name": "deep", "level": "high"},
                    {**BASE, "name": "qc", "role": "quality-control-engineer", "level": "high"}]
        self.assertEqual([p["name"] for p in sorted(profiles, key=profile_order)],
                         ["deep", "rev", "qc", "eng"])

    def test_check_profile_shape_each_field(self):
        check_profile_shape(BASE, ("claude-subscription",))
        for field, bad in (("role", "boss"), ("level", "huge"), ("effort", "turbo"), ("harness", "nope"),
                           ("model", " "), ("model", None)):
            with self.assertRaises(BoardError, msg=(field, bad)):
                check_profile_shape({**BASE, field: bad}, ("claude-subscription",))

    def test_check_profile_shape_opencode_needs_a_pin(self):
        # Catches: an opencode profile with no pinned account, which no subscription can run.
        with self.assertRaisesRegex(BoardError, "opencode.*must pin an account"):
            check_profile_shape({**BASE, "harness": "opencode"})


class CheckProfile(unittest.TestCase):
    def test_unknown_account_is_refused(self):
        with self.assertRaisesRegex(BoardError, "unknown account 'nope'"):
            check_profile({**BASE, "account": "nope"}, ("claude-subscription",), {}, [])

    def test_shape_is_checked_before_the_pin(self):
        with self.assertRaisesRegex(BoardError, "role 'boss'"):
            check_profile({**BASE, "role": "boss", "account": "nope"}, ("claude-subscription",), {}, [])


def _account(name, kind="subscription", protocol=None):
    return {"name": name, "kind": kind, "protocol": protocol}


class CheckProfiles(unittest.TestCase):
    def profiles(self, *overrides):
        return [{**BASE, "name": "eng", "enabled": True},
                {**BASE, "name": "rev", "role": "reviewer", "enabled": True}, *overrides]

    def test_check_profiles_passes_for_enabled_unpinned_on_every_subscription(self):
        subs = [(_account("s"), ["sonnet"])]
        check_profiles(self.profiles(), ("claude-subscription",), {}, subs)

    def test_check_profiles_off_profile_skips_pin_and_model(self):
        # Catches: an off profile's model checked against subscriptions (checked when turned on).
        off = {**BASE, "name": "off", "model": "m9", "enabled": False}
        check_profiles(self.profiles(off), ("claude-subscription",), {}, [(_account("s"), ["sonnet"])])

    def test_check_profiles_unpinned_model_missing_on_a_subscription(self):
        with self.assertRaisesRegex(BoardError, "not in subscription 's'"):
            check_profiles(self.profiles(), ("claude-subscription",), {}, [(_account("s"), ["opus"])])

    def test_check_profiles_pinned_model_and_harness(self):
        pinned = {**BASE, "name": "pin", "account": "oa", "model": "m1", "enabled": True}
        oa = _account("oa", kind="api", protocol="anthropic-messages")
        check_profiles(self.profiles(pinned), ("claude-subscription",), {"oa": (oa, ["m1"])}, [])
        with self.assertRaisesRegex(BoardError, "cannot use account"):
            check_profiles(self.profiles(pinned), ("claude-subscription",),
                           {"oa": (_account("oa", kind="api", protocol="openai-chat"), ["m1"])}, [])

    def test_check_profiles_names_the_first_problem_in_list_order(self):
        # Catches: every shape checked before any pin, which names a later profile's bad shape first.
        first = {**BASE, "name": "a", "model": "m9", "enabled": True}
        second = {**BASE, "name": "b", "effort": "turbo"}
        with self.assertRaisesRegex(BoardError, "profile a: model 'm9' is not in subscription"):
            check_profiles([first, second], ("claude-subscription",), {}, [(_account("s"), ["sonnet"])])

    def test_check_profiles_requires_engineer_and_reviewer(self):
        with self.assertRaisesRegex(BoardError, "at least one reviewer profile"):
            check_profiles([{**BASE, "name": "eng", "enabled": True}], ("claude-subscription",), {}, [])


if __name__ == "__main__":
    unittest.main()
