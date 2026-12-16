"""omi_board.settings.adapters.setting_file: reading and rewriting .omi/omi-setting.json."""
import json
import tempfile
import unittest

from helpers import make_root

from omi_board.settings.adapters.setting_file import SettingFile
from omi_board.shared.domain.errors import BoardError


class SettingFileTest(unittest.TestCase):
    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(SettingFile(make_root(tmp)).read(), (None, None))

    def test_read_parses_and_rewrite_drops_the_squad_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp, {"version": 1, "squad": {"runner": "docker"}, "skills": {"mode": "block"}})
            path = root / ".omi/omi-setting.json"
            raw, setting = SettingFile(root).read()
            self.assertEqual(setting["squad"]["runner"], "docker")
            SettingFile(root).rewrite(raw, setting)
            rewritten = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("squad", rewritten)
            self.assertEqual(rewritten["skills"], {"mode": "block"})
            self.assertEqual((root / ".omi/omi-setting.json.bak").read_bytes(), raw)

    def test_bad_json_is_a_board_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp, "{not json")
            with self.assertRaisesRegex(BoardError, r"\.omi/omi-setting\.json:"):
                SettingFile(root).read()


if __name__ == "__main__":
    unittest.main()
