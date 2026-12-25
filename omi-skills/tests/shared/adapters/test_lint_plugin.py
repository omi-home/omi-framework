"""lint_plugin.locate: env override, checkout sibling, installed plugin, then None."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import helpers  # noqa: F401,E402
from omi_skills.shared.adapters import lint_plugin  # noqa: E402


class LocateLint(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "ws"
        self.root.mkdir()
        self.home = self.tmp / "home"
        self.mine, self.other = self.tmp / "mine", self.tmp / "other"
        self.mine.mkdir()
        self.other.mkdir()
        installed = self.home / ".claude" / "plugins" / "installed_plugins.json"
        installed.parent.mkdir(parents=True)
        installed.write_text(json.dumps({"version": 2, "plugins": {"omi-lint@omi-framework": [
            {"scope": "project", "projectPath": "C:\\elsewhere", "installPath": str(self.other)},
            {"scope": "project", "projectPath": str(self.root).upper(), "installPath": str(self.mine)},
        ]}}), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_env_override_wins_over_sibling_and_installed(self):
        # Catches: an installed omi-lint shadowing an explicit OMI_LINT_DIR.
        override = self.tmp / "override"
        override.mkdir()
        sibling = self.tmp / "checkout" / "omi-lint"
        sibling.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": str(override)}), \
                mock.patch.object(lint_plugin, "PLUGIN_DIR", self.tmp / "checkout" / "omi-skills"):
            self.assertEqual(lint_plugin.locate(self.root, self.home), override)

    def test_sibling_wins_over_installed_and_absent_falls_back(self):
        # Catches: a checkout's omi-skills using an installed omi-lint instead of the checkout's sibling.
        sibling = self.tmp / "checkout" / "omi-lint"
        sibling.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": ""}), \
                mock.patch.object(lint_plugin, "PLUGIN_DIR", self.tmp / "checkout" / "omi-skills"):
            self.assertEqual(lint_plugin.locate(self.root, self.home), sibling)
            sibling.rmdir()
            self.assertEqual(lint_plugin.locate(self.root, self.home), self.mine)

    def test_installed_matches_only_this_project(self):
        # Catches: another workspace's install being picked.
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": ""}), \
                mock.patch.object(lint_plugin, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-skills"):
            self.assertEqual(lint_plugin.locate(self.root, self.home), self.mine)
            self.assertIsNone(lint_plugin.locate(self.tmp / "elsewhere", self.home))

    def test_none_when_there_is_no_omi_lint(self):
        # Catches: a missing omi-lint silently reading as a clean result.
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": ""}), \
                mock.patch.object(lint_plugin, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-skills"):
            self.assertIsNone(lint_plugin.locate(self.root, self.tmp / "nohome"))

    def test_workspace_is_the_nearest_folder_above_that_has_omi_lint(self):
        # Catches: a wrapper started in a subfolder not finding the workspace's installed omi-lint,
        # or finding a farther ancestor's instead of the nearest one.
        inner = self.root / "a" / "b"
        inner.mkdir(parents=True)
        home = self.tmp / "home-near"
        installed = home / ".claude" / "plugins" / "installed_plugins.json"
        installed.parent.mkdir(parents=True)
        installed.write_text(json.dumps({"version": 2, "plugins": {"omi-lint@omi-framework": [
            {"scope": "project", "projectPath": str(self.root.resolve()), "installPath": str(self.mine)},
            {"scope": "project", "projectPath": str((self.root / "a").resolve()), "installPath": str(self.other)},
        ]}}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": ""}), \
                mock.patch.object(lint_plugin, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-skills"):
            self.assertEqual(lint_plugin._workspace([], home=home, cwd=inner), self.root / "a")
            self.assertEqual(lint_plugin._workspace([], home=home, cwd=self.root), self.root)

    def test_workspace_is_none_when_no_folder_above_has_omi_lint(self):
        # Catches: a subfolder of a workspace without omi-lint reading as that workspace's.
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": ""}), \
                mock.patch.object(lint_plugin, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-skills"):
            self.assertIsNone(lint_plugin._workspace([], home=self.tmp / "nohome", cwd=self.root))

    def test_workspace_takes_a_given_root_as_it_is(self):
        # Catches: a given --root or CLAUDE_PROJECT_DIR falling back to a parent folder, so the
        # wrapper runs another workspace's omi-lint (or finds none where the given root has one).
        given = self.tmp / "given"
        env_root = self.tmp / "env-root"
        with mock.patch.dict(os.environ, {"OMI_LINT_DIR": "", "CLAUDE_PROJECT_DIR": str(env_root)}), \
                mock.patch.object(lint_plugin, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-skills"):
            self.assertEqual(lint_plugin._workspace(["--root", str(given)], home=self.home, cwd=self.root), given)
            self.assertEqual(lint_plugin._workspace([f"--root={given}"], home=self.home, cwd=self.root), given)
            self.assertEqual(lint_plugin._workspace([], home=self.home, cwd=self.root), env_root)


if __name__ == "__main__":
    unittest.main()
