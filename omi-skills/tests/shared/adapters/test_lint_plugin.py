"""lint_plugin.locate: env override, checkout sibling, installed plugin, then None."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from omi_skills.shared.adapters import lint_plugin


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


if __name__ == "__main__":
    unittest.main()
