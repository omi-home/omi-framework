"""Docker commands: `setup` runs where omi-board is not installed."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_root, run_cli
from omi_squad.shared.domain.errors import ConfigError


class Setup(unittest.TestCase):
    def test_setup_runs_with_no_omi_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp) / "ws", {"version": 1, "skills": {"apps": [], "mode": "block"}})
            missing = ConfigError("omi-board not found")
            with mock.patch.dict(os.environ, {"OMI_SKILLS_DIR": str(PLUGIN.parent / "omi-skills")}), \
                    mock.patch("omi_squad.shared.adapters.board_client.locate_plugin", side_effect=missing):
                code, out, err = run_cli(root, "setup")
            self.assertEqual(code, 0, err)
            self.assertTrue((root / ".claude" / "AGENTS.md").is_file())
