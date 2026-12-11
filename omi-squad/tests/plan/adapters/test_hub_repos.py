"""Hub repos adapter (plan/adapters/hub_repos): push_base and the git-backed sync cases, on real git."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from fake_squad import add_account
from helpers import PLUGIN, git, make_repo, make_root
from omi_squad.entry import wiring
from omi_squad.plan.adapters.hub_repos import HubRepos
from omi_squad.plan.use_cases.init import init
from omi_squad.plan.use_cases.sync import sync
from omi_squad.shared.domain.paths import hub_path
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.errors import SquadError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go"}]}}


class HubReposAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", SETTING)
        self.host = make_repo(self.root / "sandbox" / "api", {"a.go": "package a\n", "shared.go": "package a\n"})
        self.sq = settings_file.load(self.root)
        self.board = BoardClient(self.root, SCRIPT)
        (self.root / "docs" / "plans").mkdir(parents=True)
        shutil.copy(FIXTURES / "plan-two-tasks.md", self.root / "docs" / "plans" / "p.md")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("doc", "approve", "docs/plans/p.md")
        add_account(self.root, "A", "tok-A", "--kind", "subscription")

    def tearDown(self):
        self._tmp.cleanup()

    def _init(self):
        import dataclasses
        from fake_ports import PlanFakeDaemon
        init(dataclasses.replace(wiring.plan_ports(self.sq, self.board), containers=PlanFakeDaemon()),
             self.sq, "docs/plans/p.md")

    def hub_commit(self, files, message="feat: on hub"):
        """A commit pushed to hub develop from a scratch clone (as a merged task would)."""
        scratch = Path(self._tmp.name) / f"scratch-{len(message)}-{len(files)}"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(hub_path(self.sq, "sandbox/api")),
                        str(scratch)], check=True)
        git(scratch, "config", "user.name", "t"); git(scratch, "config", "user.email", "t@localhost")
        for name, text in files.items():
            (scratch / name).write_text(text, encoding="utf-8")
        git(scratch, "add", "-A"); git(scratch, "commit", "-q", "-m", message); git(scratch, "push", "-q")
        return git(scratch, "rev-parse", "HEAD")

    def test_push_base_pushes_a_host_commit(self):
        # Catches: a host commit made after init never reaching the hub until the
        # next init, so quality-control (which pushes first) would check a stale sha.
        self._init()
        (self.host / "a.go").write_text("package a // host ahead\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: host ahead")
        self.assertNotEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                            git(self.host, "rev-parse", "develop"))
        HubRepos(self.sq).push_base("sandbox/api")
        self.assertEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))

    def test_sync_fast_forward(self):
        self._init()
        sha = self.hub_commit({"x.go": "package a\n"})
        self.assertEqual(sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api"), sha)
        self.assertEqual(git(self.host, "rev-parse", "develop"), sha)
        self.assertTrue((self.host / "x.go").exists())
        git(self.host, "switch", "-q", "-c", "feature")
        sha2 = self.hub_commit({"z.go": "package a\n"}, "feat: second on hub")
        self.assertEqual(sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api"), sha2)
        self.assertEqual(git(self.host, "rev-parse", "develop"), sha2)

    def test_sync_refuses_dirty(self):
        self._init()
        (self.host / "a.go").write_text("package b\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: uncommitted changes; commit or stash them first")

    def test_sync_refuses_non_ff(self):
        self._init()
        self.hub_commit({"x.go": "package a\n"})
        (self.host / "y.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: y")
        with self.assertRaises(SquadError) as ctx:
            sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertIn("cannot fast-forward host develop from the hub", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
