"""Naming: slugs, groups, display and container names, labels."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_root
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.domain import naming

SKILLS = PLUGIN.parent / "omi-skills"


class Naming(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1, "skills": {
            "apps": [{"path": "sandbox/api", "stack": "go"}]}})
        self.sq = settings_file.load(self.root)
        self._env = mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(SKILLS)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_names(self):
        self.assertEqual(naming.slug("My Work_2"), "my-work-2")
        self.assertEqual(naming.slug("--A..b--"), "a-b")
        self.assertEqual(naming.display_name("engineer-deep", "claude-opus-5-5", "high"),
                         "engineer-deep-opus-5-5-high")
        self.assertEqual(naming.display_name("engineer-alt", "kimi-k2", "medium"), "engineer-alt-kimi-k2-medium")
        self.assertEqual(naming.workspace_name(self.sq), "ws")
        self.assertEqual(naming.group(self.sq, "OMI-104"), "omi-104-ws")
        self.assertEqual(naming.group(self.sq, "release"), "release-ws")

    def test_display_name_carries_harness(self):
        # Catches: a profile switched to another harness reusing the old harness's container name.
        self.assertEqual(naming.display_name("eng-x", "m1", "medium"), "eng-x-m1-medium")
        self.assertEqual(naming.display_name("eng-x", "m1", "medium", "opencode"), "eng-x-m1-medium-opencode")


if __name__ == "__main__":
    unittest.main()
