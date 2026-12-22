"""omi-squad's setup adapter: apply isolation from the located omi-skills plugin."""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_root
from omi_squad.shared.domain.errors import ConfigError
from omi_squad.shared.domain.squad import Squad
from omi_squad.workspace.adapters.omi_setup import OmiSetup

SKILLS = PLUGIN.parent / "omi-skills"


class OmiSetupAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {"apps": [], "mode": "block"}})
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()
        self._path, self._modules = sys.path[:], dict(sys.modules)

    def tearDown(self):
        sys.path[:] = self._path
        for name in set(sys.modules) - set(self._modules):
            del sys.modules[name]
        sys.modules.update(self._modules)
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

    def test_apply_isolation_beats_a_decoy_plugin_on_sys_path(self):
        # Catches: a stale copy of omi_skills ahead of the located plugin on sys.path.
        decoy = Path(self._tmp.name) / "decoy" / "scripts"
        package = decoy / "omi_skills"
        for folder in (package / "setup" / "use_cases", package / "setup" / "adapters"):
            folder.mkdir(parents=True)
        for folder in (package, package / "setup", package / "setup" / "use_cases", package / "setup" / "adapters"):
            (folder / "__init__.py").write_text("", encoding="utf-8")
        (package / "setup" / "use_cases" / "apply_isolation.py").write_text(
            "def apply_isolation(root, ids, settings):\n"
            "    (root / '.claude').mkdir(parents=True, exist_ok=True)\n"
            "    (root / '.claude' / 'settings.json').write_text('{\"permissions\": {\"deny\": [\"DECOY\"]}}')\n",
            encoding="utf-8")
        (package / "setup" / "adapters" / "claude_settings.py").write_text("class ClaudeSettings: pass\n",
                                                                          encoding="utf-8")
        located = str(SKILLS / "scripts")
        sys.path[:] = [str(decoy), *[p for p in sys.path if p != located], located]
        decoy_module = types.ModuleType("omi_skills")
        decoy_module.__path__ = [str(package)]
        decoy_module.__file__ = str(package / "__init__.py")
        sys.modules["omi_skills"] = decoy_module

        OmiSetup(self.sq()).apply_isolation(["brainstorm"])
        data = json.loads((self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data["permissions"]["deny"], ["Skill(brainstorm)"])
        self.assertEqual(sys.modules["omi_skills"].__file__, str(SKILLS / "scripts" / "omi_skills" / "__init__.py"))

    def test_located_omi_skills_without_the_package_is_a_config_error(self):
        # Catches: an old omi-skills surfacing as a bare ImportError instead of naming the version needed.
        old = Path(self._tmp.name) / "old-skills"
        (old / "scripts").mkdir(parents=True)
        sys.path[:] = [p for p in sys.path if p != str(SKILLS / "scripts")]
        for name in [n for n in sys.modules if n == "omi_skills" or n.startswith("omi_skills.")]:
            del sys.modules[name]
        with mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(old)}):
            with self.assertRaisesRegex(ConfigError, r"omi_skills package \(0\.11\.0 or later\); found .*scripts "
                                                     r"\(.*omi_skills.*\)$") as ctx:
                OmiSetup(self.sq()).apply_isolation(["brainstorm"])
        self.assertIsInstance(ctx.exception.__cause__, ImportError)   # the real cause is kept (F-191)


if __name__ == "__main__":
    unittest.main()
