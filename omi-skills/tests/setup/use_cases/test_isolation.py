"""isolation use case: skills from other sources visible in the project, through the settings port."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.claude_settings import ClaudeSettings  # noqa: E402
from omi_skills.setup.use_cases.isolation import isolation  # noqa: E402


class Isolation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root, self.home = base / "proj", base / "home"
        self.claude = ClaudeSettings()
        skill = "---\nname: {n}\ndescription: >\n  {d}\n---\nbody\n"
        make_project(self.home / ".claude", None, {
            "settings.json": json.dumps({"enabledPlugins": {"helper@market": True, "off@market": True,
                                                            "acct@synced": True, "lib@synced": True}}),
            "plugins/installed_plugins.json": json.dumps({"plugins": {
                "helper@market": [{"scope": "project", "projectPath": str(self.root),
                                   "installPath": str(base / "pl" / "helper")}],
                "off@market": [{"scope": "user", "installPath": str(base / "pl" / "off")}],
                "elsewhere@market": [{"scope": "project", "projectPath": str(base / "other"),
                                      "installPath": str(base / "pl" / "helper")}],
                "omi-skills@omi-framework": [{"scope": "user", "installPath": str(base / "pl" / "helper")}],
            }}),
            "skills/notes/SKILL.md": skill.format(n="notes", d="Keep a diary."),
            "plugins/synced/bucket/abc~g2/.claude-plugin/plugin.json": json.dumps({"name": "lib"}),
            "plugins/synced/bucket/abc~g2/skills/tdd2/SKILL.md": skill.format(n="tdd2", d="Red-green TDD."),
        })
        make_project(base / "pl", None, {
            "helper/skills/systematic/SKILL.md": skill.format(n="systematic", d="Find the root cause of bugs."),
            "helper/skills/drive/SKILL.md": skill.format(
                n="drive", d="Click through pages. Not for: planning, debugging or UI design."),
            "off/skills/x/SKILL.md": skill.format(n="x", d="Write a commit message."),
        })
        make_project(self.root, None, {
            ".claude/settings.json": json.dumps({"enabledPlugins": {"off@market": False}, "model": "opus"}),
            ".claude/skills/tdd/SKILL.md": skill.format(n="tdd", d="Test-driven development."),
        })

    def tearDown(self):
        self._tmp.cleanup()

    def test_lists_visible_skills_and_flags_overlaps(self):
        # Catches: listing plugins of other projects, disabled ones or omi itself; missed overlaps.
        r = isolation(self.root, self.home, self.claude)
        self.assertEqual([(p["id"], p["jobs"]) for p in r["plugins"]],
                         [("helper@market", ["debug"]), ("acct@synced", []), ("lib@synced", ["execute"])])
        self.assertTrue(any(n.startswith("acct@synced: synced from claude.ai, not found") for n in r["notes"]))
        self.assertEqual([(s["name"], s["source"], s["jobs"]) for s in r["skills"]],
                         [("notes", "personal", []), ("tdd", "project", ["execute"])])


if __name__ == "__main__":
    unittest.main()
