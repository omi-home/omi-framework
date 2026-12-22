"""The sync use case (plan/use_cases/sync): dirty check, branch choice and error mapping over a fake git."""
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from fake_ports import plan_fake_ports
from omi_squad.plan.use_cases.sync import sync
from omi_squad.shared.domain.errors import DirtyHost, SquadError
from omi_squad.shared.domain.squad import Squad


class FakeGit:
    """Scripted git: answers by argv tail, records (repo, args)."""

    def __init__(self, answers=None, fail_on=None):
        self.answers = dict(answers or {})
        self.fail_on = fail_on
        self.calls = []

    def run(self, repo, *args, check=True):
        self.calls.append((str(repo), args))
        if self.fail_on and args and args[0] == self.fail_on:
            raise SquadError(f"git {args[0]}: boom")
        return self.answers.get(args[0], "")


class SyncFakes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[{"path": "sandbox/api"}], label="x")

    def tearDown(self):
        self._tmp.cleanup()

    def _ports(self, git):
        return plan_fake_ports(git=git)

    def test_dirty_host_is_refused(self):
        git = FakeGit({"status": " M a.go\n"})
        with self.assertRaises(SquadError) as ctx:
            sync(self._ports(git), self.sq, "sandbox/api")
        self.assertIsInstance(ctx.exception, DirtyHost)
        self.assertEqual(str(ctx.exception), "sandbox/api: uncommitted changes; commit or stash them first")
        self.assertEqual([a for _, a in git.calls], [("status", "--porcelain", "--untracked-files=no")])

    def test_on_base_pulls_ff_only(self):
        git = FakeGit({"branch": "develop", "rev-parse": "abc123"})
        self.assertEqual(sync(self._ports(git), self.sq, "sandbox/api"), "abc123")
        verbs = [a[0] for _, a in git.calls]
        self.assertEqual(verbs, ["status", "branch", "pull", "rev-parse"])
        pull = git.calls[2][1]
        self.assertIn("--ff-only", pull)
        self.assertEqual(git.calls[0][0], str(self.sq.root / "sandbox/api"))

    def test_off_base_fetches(self):
        git = FakeGit({"branch": "feature", "rev-parse": "def456"})
        self.assertEqual(sync(self._ports(git), self.sq, "sandbox/api"), "def456")
        fetch = git.calls[2][1]
        self.assertEqual(fetch[:3], ("fetch", "-q", str(self.sq.root / ".omi" / "squad" / "hub" / "sandbox--api.git")))
        self.assertEqual(fetch[3], "refs/heads/develop:refs/heads/develop")

    def test_non_ff_maps_the_error(self):
        git = FakeGit({"branch": "develop"}, fail_on="pull")
        with self.assertRaises(SquadError) as ctx:
            sync(self._ports(git), self.sq, "sandbox/api")
        self.assertIn("cannot fast-forward host develop from the hub (boom)", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
