"""ClaudeSettings adapter: reads skill frontmatter and writes settings without losing keys."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.claude_settings import ClaudeSettings  # noqa: E402


class ClaudeSettingsAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.settings = ClaudeSettings()

    def tearDown(self):
        self._tmp.cleanup()

    def test_skills_in_reads_frontmatter_and_jobs(self):
        # Catches: a skill's name or overlapping job missed because its frontmatter is folded.
        folder = self.root / "skills"
        (folder / "tdd").mkdir(parents=True)
        (folder / "tdd" / "SKILL.md").write_text("---\nname: tdd\ndescription: >\n  Red-green TDD.\n---\nbody\n",
                                                encoding="utf-8")
        self.assertEqual(self.settings.skills_in(folder), [{"name": "tdd", "jobs": ["execute"]}])

    def test_strict_settings_refuses_bad_shapes_and_write_round_trips(self):
        # Catches: an odd settings shape being overwritten, or a rewrite losing other keys.
        path = self.root / "settings.json"
        path.write_text('{"permissions": null}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.settings.strict(path)
        self.assertEqual(path.read_text(encoding="utf-8"), '{"permissions": null}')
        self.settings.write_json(path, {"model": "opus", "permissions": {"deny": []}})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         {"model": "opus", "permissions": {"deny": []}})
        self.assertTrue(path.read_text(encoding="utf-8").endswith("\n"))


if __name__ == "__main__":
    unittest.main()
