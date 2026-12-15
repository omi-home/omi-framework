"""The setup use case (workspace/use_cases/setup): main's role file, skill deny list, no squad section."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_root, run_cli
from omi_squad.entry import wiring
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.squad import Squad
from omi_squad.workspace.domain.status_text import MAIN_DENY
from omi_squad.workspace.use_cases.setup import setup

SKILLS = PLUGIN.parent / "omi-skills"


class Setup(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {"apps": [], "mode": "block"}})
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def setup(self):
        sq = Squad(root=self.root, base_branch="", max_parallel=0, max_attempts=0, gate_slots=0, profiles={},
                   apps=[], label="")   # setup needs only the root, even when the setting still has a squad section
        return setup(wiring.workspace_ports(sq, BoardClient(self.root)), sq)

    def settings(self):
        return json.loads((self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))

    def test_setup_fresh(self):
        changed = self.setup()
        self.assertIn(".claude/AGENTS.md created", changed)
        agents = (self.root / ".claude" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(agents, (PLUGIN / "templates" / "main" / "AGENTS.md").read_text(encoding="utf-8"))
        deny = self.settings()["permissions"]["deny"]
        self.assertEqual(sorted(deny), sorted(f"Skill({s})" for s in MAIN_DENY))
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        self.assertNotIn("squad", setting)   # squad settings live on omi-board; a section would fail every command
        self.assertEqual(setting["skills"], {"apps": [], "mode": "block"})

    def test_setup_idempotent_and_never_overwrites(self):
        # Catches: setup clobbering the user's role file, squad section, other settings, or duplicating rules.
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "AGENTS.md").write_text("my own role\n", encoding="utf-8")
        (self.root / ".claude" / "settings.json").write_text(json.dumps(
            {"permissions": {"allow": ["Bash(git push:*)"], "deny": ["Skill(omi-skills:execute)"]},
             "enabledPlugins": {"omi-skills@omi-framework": True}}), encoding="utf-8")
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        setting["squad"] = {"maxParallel": 3}
        (self.root / ".omi" / "omi-setting.json").write_text(json.dumps(setting), encoding="utf-8")
        self.setup()
        self.assertEqual(self.setup(), [])
        self.assertEqual((self.root / ".claude" / "AGENTS.md").read_text(encoding="utf-8"), "my own role\n")
        settings = self.settings()
        self.assertEqual(len(settings["permissions"]["deny"]), len(MAIN_DENY))
        self.assertEqual(settings["permissions"]["allow"], ["Bash(git push:*)"])
        self.assertTrue(settings["enabledPlugins"]["omi-skills@omi-framework"])
        setting = json.loads((self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8"))
        self.assertEqual(setting["squad"], {"maxParallel": 3})

    def test_main_keeps_its_skills(self):
        kept = {"brainstorm", "plan", "review-feedback", "ui-design", "setup", "brief"}
        denied = {s.split(":")[1] for s in MAIN_DENY}
        self.assertIn("quality-control", denied)
        self.assertEqual(kept & denied, set())
        self.assertEqual(kept | denied, {p.name for p in (SKILLS / "skills").iterdir() if p.is_dir()})




if __name__ == "__main__":
    unittest.main()
