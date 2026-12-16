"""omi_board.profiles.domain.profile_rules: a profile's own shape and its order."""
import unittest

from omi_board.profiles.domain.profile_rules import check_profile_shape, profile_order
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


if __name__ == "__main__":
    unittest.main()
