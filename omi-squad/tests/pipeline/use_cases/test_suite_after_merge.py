"""suite_after_merge: one full suite per develop commit, after the merges, when the run goes idle."""
import dataclasses
import unittest
from pathlib import PurePosixPath
from types import SimpleNamespace
from unittest import mock

import helpers  # noqa: F401
from fake_ports import FakeMergeLock, FakeRepos, FakeState, pipeline_fake_ports
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.pipeline.use_cases.suite_after_merge import suite_after_merge
from omi_squad.shared.domain.errors import InfraError

REPO = "sandbox/api"
KEY = "suite-sandbox--api"
VERIFY = [{"run": "pytest -q", "related": {"run": "pytest -q {tests}", "match": "tests/**/test_*.py"}}]


class FakeGit:
    def __init__(self, sha="sha2", subjects=()):
        self.sha, self.subjects, self.calls = sha, list(subjects), []

    def run(self, repo, *args, check=True):
        self.calls.append((str(repo), args))
        if args[0] == "rev-parse":
            return self.sha
        if args[0] == "log":
            return "\n".join(self.subjects)
        raise AssertionError(args)


class SuiteRun:
    def __init__(self, suite=None, state=None, sha="sha2", subjects=(), lock=None, git=None):
        self.git = git or FakeGit(sha, subjects)
        self.suite = mock.Mock(return_value=(True, "verify: ok")) if suite is None else suite
        self.state = FakeState(states={KEY: state} if state else None)
        self.lock = lock or FakeMergeLock()
        self.removed = []
        containers = mock.Mock(remove_group=self.removed.append)
        self.sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef1234", base_branch="develop",
                                  apps=[{"path": REPO, "verify": VERIFY}])
        self.p = dataclasses.replace(
            pipeline_fake_ports(state=self.state, merge_lock=self.lock, containers=containers,
                                release_suite=SimpleNamespace(full_suite=self.suite)),
            git=self.git, repos=FakeRepos(REPO))
        self.stop = suite_after_merge(self.p, self.sq, REPO)


class SuiteAfterMerge(unittest.TestCase):
    def test_first_run_runs_the_full_suite_and_removes_the_group(self):
        r = SuiteRun()
        self.assertIsNone(r.stop)
        r.suite.assert_called_once_with(r.sq, REPO, owner="suite")
        self.assertEqual(r.removed, ["suite"])
        state = r.state.load(KEY)
        self.assertEqual((state["sha"], state["ok"], state["text"], state["green"]),
                         ("sha2", True, "verify: ok", "sha2"))
        self.assertEqual(r.lock.calls, [("lock_live", KEY), ("lock", KEY), ("unlock", KEY)])

    def test_develop_moved_since_the_last_run_runs_again(self):
        r = SuiteRun(state={"sha": "sha1", "ok": True, "text": "verify: ok", "green": "sha1"})
        self.assertIsNone(r.stop)
        r.suite.assert_called_once()
        self.assertEqual(r.state.load(KEY)["sha"], "sha2")

    def test_unchanged_and_ok_does_nothing(self):
        r = SuiteRun(state={"sha": "sha2", "ok": True, "text": "verify: ok", "green": "sha2"})
        self.assertIsNone(r.stop)
        r.suite.assert_not_called()
        self.assertEqual(r.removed, [])

    def test_unchanged_and_fail_returns_the_stored_stop_without_running(self):
        text = "pytest -q: FAIL exit 1 (full log /runs/suite-sandbox--api-1.log)"
        detail = "the full suite fails on develop:\n" + text + "\nmerged since the last green suite: feat: x"
        r = SuiteRun(state={"sha": "sha2", "ok": False, "text": text, "green": "sha1"},
                     subjects=["feat: x"])
        self.assertEqual((r.stop.key, r.stop.kind, r.stop.detail), (REPO, "suite_fail", detail))
        r.suite.assert_not_called()
        self.assertEqual(r.removed, [])

    def test_pass_sets_green(self):
        r = SuiteRun(state={"sha": "sha1", "ok": False, "text": "pytest -q: FAIL", "green": "sha0"})
        self.assertIsNone(r.stop)
        self.assertEqual(r.state.load(KEY)["green"], "sha2")
        self.assertEqual(r.state.load(KEY)["text"], "verify: ok")

    def test_fail_keeps_green_and_names_the_commits_merged_since_it(self):
        text = "pytest -q: FAIL exit 1 (full log /runs/suite-sandbox--api-1.log)"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)),
                     state={"sha": "sha1", "ok": True, "text": "ok", "green": "sha1"},
                     subjects=["feat: a", "fix: b"])
        self.assertEqual((r.stop.key, r.stop.kind), (REPO, "suite_fail"))
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\n" + text +
                         "\nmerged since the last green suite: feat: a, fix: b")
        state = r.state.load(KEY)
        self.assertEqual((state["sha"], state["ok"], state["text"], state["green"]),
                         ("sha2", False, text, "sha1"))
        self.assertEqual(r.removed, ["suite"])
        self.assertEqual(r.git.calls[-1], ("/w/.omi/squad/hub/sandbox--api.git",
                                          ("log", "--format=%s", "sha1..sha2")))

    def test_first_fail_without_a_green_omits_the_merged_line(self):
        text = "pytest -q: FAIL exit 1"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)))
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\n" + text)
        self.assertIsNone(r.state.load(KEY)["green"])
        self.assertEqual([args for _, args in r.git.calls if args[0] == "log"], [])

    def test_infra_error_returns_an_infra_stop_and_stores_nothing(self):
        before = {"sha": "sha1", "ok": True, "text": "ok", "green": "sha1"}
        r = SuiteRun(suite=mock.Mock(side_effect=InfraError("docker down")), state=before)
        self.assertEqual((r.stop.key, r.stop.kind, r.stop.detail), (REPO, "infra", "docker down"))
        self.assertEqual(r.state.saved, [])
        self.assertEqual(r.removed, ["suite"])
        r.suite = mock.Mock(return_value=(True, "verify: ok"))
        r.p = dataclasses.replace(r.p, release_suite=SimpleNamespace(full_suite=r.suite))
        self.assertIsNone(suite_after_merge(r.p, r.sq, REPO))
        r.suite.assert_called_once()

    def test_develop_moving_during_the_suite_counts_for_the_sha_read_first(self):
        git = FakeGit("sha2")

        def slow_suite(sq, repo, owner):
            git.sha = "sha3"
            return True, "verify: ok"

        r = SuiteRun(suite=slow_suite, git=git)
        self.assertIsNone(r.stop)
        self.assertEqual(r.state.load(KEY)["sha"], "sha2")
        self.assertEqual(r.state.load(KEY)["green"], "sha2")

    def test_held_suite_lock_returns_none_without_running(self):
        r = SuiteRun(lock=FakeMergeLock(held={KEY}))
        self.assertIsNone(r.stop)
        r.suite.assert_not_called()
        self.assertEqual(r.state.saved, [])


if __name__ == "__main__":
    unittest.main()
