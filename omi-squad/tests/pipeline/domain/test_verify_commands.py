"""The gate's verify commands: only the repo's apps, and only commands covering the task's files."""
import unittest
from pathlib import Path

import helpers  # noqa: F401
from omi_squad.pipeline.domain.verify_commands import _verify_commands
from omi_squad.shared.domain.squad import Squad


def squad(apps) -> Squad:
    return Squad(root=Path("/ws"), base_branch="develop", max_parallel=1, max_attempts=3, gate_slots=1,
                 profiles={}, apps=apps, label="ws")


REPOS = {"sandbox/api": "sandbox/api", "sandbox/web": "sandbox/web"}


class VerifyCommands(unittest.TestCase):
    def test_other_repos_apps_are_left_out(self):
        sq = squad([{"path": "sandbox/api", "verify": ["test-api"]}, {"path": "sandbox/web", "verify": ["test-web"]}])
        self.assertEqual(_verify_commands(sq, "sandbox/api", REPOS.get), ([("sandbox/api", "test-api")], []))

    def test_files_keep_only_covering_commands(self):
        sq = squad([{"path": "sandbox/api", "verify": [{"run": "test-a", "paths": ["a.go"]},
                                                         {"run": "test-web", "paths": ["web"]}, "always"]}])
        selected, skipped = _verify_commands(sq, "sandbox/api", REPOS.get, ["a.go"])
        self.assertEqual(selected, [("sandbox/api", "test-a"), ("sandbox/api", "always")])
        self.assertEqual(skipped, ["test-web"])


if __name__ == "__main__":
    unittest.main()
