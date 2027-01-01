"""omi_board.settings.domain.settings_rules: the setting words, their ranges and the check."""
import unittest

from omi_board.settings.domain.settings_rules import DEFAULTS, check_setting
from omi_board.shared.domain.errors import BoardError


class SettingsRules(unittest.TestCase):
    def test_check_setting_rules(self):
        for key, value in (("runner", "local"), ("max_parallel", "0"), ("max_attempts", "1.5"),
                           ("quota_threshold", "101"), ("quota_threshold", "0"), ("colour", "red"),
                           ("max_parallel", "²"), ("account_pick", "random")):
            with self.assertRaises(BoardError, msg=(key, value)):
                check_setting(key, value)

    def test_check_setting_returns_the_text_to_store(self):
        self.assertEqual(check_setting("max_parallel", "03"), "3")
        self.assertEqual(check_setting("quota_threshold", 80), "80")
        self.assertEqual(check_setting("runner", " docker "), "docker")

    def test_gate_slots_and_refresh_ranges(self):
        # Catches: gate_slots accepting values outside 1..8, or quota_refresh_minutes a negative or over-a-day value.
        with self.assertRaises(BoardError) as cm:
            check_setting("gate_slots", "9")
        self.assertEqual(str(cm.exception), "gate_slots '9' must be a whole number 1..8")
        self.assertEqual(check_setting("quota_refresh_minutes", "0"), "0")
        self.assertEqual(check_setting("quota_refresh_minutes", "1440"), "1440")
        with self.assertRaises(BoardError) as cm:
            check_setting("quota_refresh_minutes", "1441")
        self.assertEqual(str(cm.exception), "quota_refresh_minutes '1441' must be a whole number 0..1440")

    def test_quality_control_docker_is_off_by_default_and_on_or_off(self):
        # Catches: Docker given without being asked for, or a word other than on/off stored.
        self.assertEqual(DEFAULTS["quality_control_docker"], "off")
        self.assertEqual(check_setting("quality_control_docker", "on"), "on")
        self.assertEqual(check_setting("quality_control_docker", "off"), "off")
        with self.assertRaises(BoardError) as cm:
            check_setting("quality_control_docker", "yes")
        self.assertEqual(str(cm.exception), "quality_control_docker 'yes' must be on or off")

    def test_quota_stop_is_off_by_default_and_on_or_off(self):
        # Catches: quota_stop given without being asked for, a word other than on/off stored, or out of order.
        self.assertEqual(DEFAULTS["quota_stop"], "off")
        self.assertEqual(list(DEFAULTS).index("quota_stop"), list(DEFAULTS).index("quota_threshold") + 1)
        self.assertEqual(check_setting("quota_stop", "on"), "on")
        self.assertEqual(check_setting("quota_stop", "off"), "off")
        with self.assertRaises(BoardError) as cm:
            check_setting("quota_stop", "yes")
        self.assertEqual(str(cm.exception), "quota_stop 'yes' must be on or off")

    def test_defaults(self):
        self.assertEqual(DEFAULTS["gate_slots"], 2)
        self.assertEqual(DEFAULTS["quota_refresh_minutes"], 10)
        self.assertEqual(DEFAULTS["account_pick"], "priority")


if __name__ == "__main__":
    unittest.main()
