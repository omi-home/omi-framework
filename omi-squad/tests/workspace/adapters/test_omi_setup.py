"""omi-squad's setup adapter: apply isolation from the located omi-skills plugin."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_root
from omi_squad.shared.domain.squad import Squad
from omi_squad.workspace.adapters.omi_setup import OmiSetup

SKILLS = PLUGIN.parent / "omi-skills"


class OmiSetupAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {"apps": [], "mode": "block"}})
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def sq(self):
        return Squad(root=self.root, base_branch="", max_parallel=0, max_attempts=0, gate_slots=0,
                     profiles={}, apps=[], label="")

    def test_apply_isolation_uses_located_plugin(self):
        # Catches: squad loading a copy of omi_setup from sys.path instead of the located plugin.
        OmiSetup(self.sq()).apply_isolation(["brainstorm"])
        data = json.loads((self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data["permissions"]["deny"], ["Skill(brainstorm)"])

        other = make_root(Path(self._tmp.name) / "cli", {"version": 1, "skills": {"apps": [], "mode": "block"}})
        cli = subprocess.run([sys.executable, str(SKILLS / "scripts" / "omi_setup.py"), "isolation",
                              "--root", str(other), "--apply", "brainstorm"], capture_output=True, text=True)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        via_cli = json.loads((other / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data, via_cli)


if __name__ == "__main__":
    unittest.main()
