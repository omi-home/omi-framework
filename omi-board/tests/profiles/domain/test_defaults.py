"""omi_board.profiles.domain.defaults: the default profiles and the profile words."""
import unittest

from omi_board.profiles.domain.defaults import DEFAULT_PROFILES, EFFORTS, QUALITY_CONTROL_PROFILE, REQUIRED_ROLES, ROLES


class Defaults(unittest.TestCase):
    def test_fresh_board_has_no_reviewer_low(self):
        # Catches: a low reviewer offered by default, though low risk tasks are not reviewed.
        self.assertNotIn("reviewer-low", [p["name"] for p in DEFAULT_PROFILES])

    def test_default_profiles_shape(self):
        # Catches: a default profile missing a field the stored defaults need, or the quality-control profile lost.
        self.assertEqual([(p["name"], p["model"], p["effort"], p["level"], p["position"]) for p in
                          sorted([*DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE], key=lambda p: p["name"])],
                         [("engineer", "sonnet", "medium", "medium", 1),
                          ("engineer-deep", "opus", "high", "high", 1),
                          ("engineer-low", "sonnet", "low", "low", 1),
                          ("quality-control-engineer", "opus", "high", "high", 1),
                          ("reviewer", "opus", "high", "high", 1),
                          ("reviewer-medium", "sonnet", "medium", "medium", 1)])
        self.assertTrue(all(not p["enabled"] for p in DEFAULT_PROFILES))
        self.assertEqual(QUALITY_CONTROL_PROFILE["role"], "quality-control-engineer")
        self.assertEqual((ROLES, REQUIRED_ROLES, EFFORTS),
                         (("engineer", "reviewer", "quality-control-engineer"), ("engineer", "reviewer"),
                          ("low", "medium", "high", "xhigh", "max")))


if __name__ == "__main__":
    unittest.main()
