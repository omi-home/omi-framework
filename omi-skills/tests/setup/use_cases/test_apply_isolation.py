"""apply_isolation use case: turn off plugins and deny skills without losing other settings."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.claude_settings import ClaudeSettings  # noqa: E402
from omi_skills.setup.use_cases.apply_isolation import apply_isolation  # noqa: E402
from omi_skills.setup.use_cases.isolation import isolation  # noqa: E402


class ApplyIsolation(unittest.TestCase):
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

    def test_apply_merges_and_hides_denied(self):
        # Catches: settings keys lost on write, duplicate deny rules, denied skills listed again.
        apply_isolation(self.root, ["helper@market", "tdd"], self.claude)
        apply_isolation(self.root, ["tdd"], self.claude)
        data = json.loads((self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data["model"], "opus")
        self.assertEqual(data["enabledPlugins"], {"off@market": False, "helper@market": False})
        self.assertEqual(data["permissions"]["deny"], ["Skill(tdd)"])
        r = isolation(self.root, self.home, self.claude)
        self.assertEqual([p["id"] for p in r["plugins"]], ["acct@synced", "lib@synced"])
        self.assertEqual([s["name"] for s in r["skills"]], ["notes"])

    def test_apply_turns_off_in_local_settings_too(self):
        # Catches: --apply writing settings.json while settings.local.json keeps the plugin on.
        local = self.root / ".claude" / "settings.local.json"
        local.write_text(json.dumps({"enabledPlugins": {"helper@market": True}, "x": 1}), encoding="utf-8")
        apply_isolation(self.root, ["helper@market"], self.claude)
        self.assertEqual(json.loads(local.read_text(encoding="utf-8")),
                         {"enabledPlugins": {"helper@market": False}, "x": 1})
        self.assertNotIn("helper@market", [p["id"] for p in isolation(self.root, self.home, self.claude)["plugins"]])

    def test_apply_refuses_what_it_cannot_round_trip(self):
        # Catches: non-UTF-8 text silently dropped from settings.json, or odd shapes overwritten.
        path = self.root / ".claude" / "settings.json"
        for raw in ('{"env": {"G": "caf\xe9"}}'.encode("cp1252"), b'{"permissions": null}', b"[1]"):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                with self.assertRaises(SystemExit):
                    apply_isolation(self.root, ["tdd"], self.claude)
                self.assertEqual(path.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
