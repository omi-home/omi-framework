"""Shared domain paths: the squad folder, a task's runs folder and its hub repo."""
import unittest
from pathlib import Path

from omi_squad.shared.domain.paths import hub_path, runs_dir, squad_dir
from omi_squad.shared.domain.squad import Squad


class Paths(unittest.TestCase):
    def test_paths_under_the_squad_folder(self):
        sq = Squad(root=Path("/w"), base_branch="develop", max_parallel=1, max_attempts=3,
                   gate_slots=1, profiles={}, apps=[], label="x")
        self.assertEqual(squad_dir(sq), Path("/w/.omi/squad"))
        self.assertEqual(runs_dir(sq), Path("/w/.omi/squad/runs"))
        self.assertEqual(runs_dir(sq, "OMI-2"), Path("/w/.omi/squad/runs/OMI-2"))
        self.assertEqual(hub_path(sq, "sandbox/api"), Path("/w/.omi/squad/hub/sandbox--api.git"))


if __name__ == "__main__":
    unittest.main()
