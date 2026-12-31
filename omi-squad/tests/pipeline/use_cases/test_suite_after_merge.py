"""suite_after_merge: one full suite per develop commit, after the merges, when the run goes idle."""
import dataclasses
import unittest
from pathlib import PurePosixPath
from types import SimpleNamespace
from unittest import mock

import helpers  # noqa: F401
from fake_ports import FakeMergeLock, FakeRepos, FakeState, FakeWarnings, pipeline_fake_ports
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.pipeline.use_cases import suite_after_merge as suite_use
from omi_squad.shared.domain.errors import InfraError, SquadError

REPO = "sandbox/api"
KEY = "suite-sandbox--api"
VERIFY = [{"run": "pytest -q", "related": {"run": "pytest -q {tests}", "match": "tests/**/test_*.py"}}]


class FakeGit:
    def __init__(self, sha="sha2", subjects=(), log=None):
        self.sha, self.subjects, self.calls = sha, list(subjects), []
        self.log = log

    def run(self, repo, *args, check=True):
        self.calls.append((str(repo), args, check))
        if args[0] == "rev-parse":
            return self.sha
        if args[0] == "log":
            if self.log == "" and check:
                raise SquadError("git log: fatal: bad revision")
            return "\n".join(self.subjects) if self.log is None else self.log
        raise AssertionError(args)


class SuiteRun:
    def __init__(self, suite=None, state=None, sha="sha2", subjects=(), lock=None, git=None,
                 remove_group=None, log=None):
        self.git = git or FakeGit(sha, subjects, log)
        if isinstance(suite, mock.Mock):
            self.suite = suite
        elif suite is None:
            self.suite = mock.Mock(return_value=(True, "pytest -q: ok"))
        else:
            self.suite = mock.Mock(side_effect=suite)
        self.state = FakeState(states={KEY: state} if state else None)
        self.lock = lock or FakeMergeLock()
        self.removed, self.events = [], []
        self.warnings = FakeWarnings()

        def remove(key):
            self.removed.append(key)
            self.events.append(("remove", key))
            if remove_group:
                return remove_group(key, len(self.removed))

        def full_suite(sq, repo, owner):
            self.events.append(("suite", owner))
            return self.suite(sq, repo, owner=owner)

        self.sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef1234", base_branch="develop",
                                  apps=[{"path": REPO, "verify": VERIFY}])
        containers = mock.Mock(remove_group=remove)
        self.p = dataclasses.replace(
            pipeline_fake_ports(state=self.state, merge_lock=self.lock, containers=containers,
                                release_suite=SimpleNamespace(full_suite=full_suite), warnings=self.warnings),
            git=self.git, repos=FakeRepos(REPO))
        self.stop = suite_use.suite_after_merge(self.p, self.sq, REPO)


class SuiteAfterMerge(unittest.TestCase):
    def test_first_run_runs_the_full_suite_and_removes_the_group(self):
        r = SuiteRun()
        self.assertIsNone(r.stop)
        self.assertEqual(r.events, [("remove", KEY), ("suite", KEY), ("remove", KEY)])
        self.assertEqual(r.removed, [KEY, KEY])
        self.assertEqual(r.state.saved[-1], (KEY, {"sha": "sha2", "ok": True, "green": "sha2"}))
        self.assertEqual(r.lock.calls, [("lock_live", KEY), ("lock", KEY), ("unlock", KEY)])

    def test_develop_moved_since_the_last_run_runs_again(self):
        r = SuiteRun(state={"sha": "sha1", "ok": True, "green": "sha1"})
        self.assertIsNone(r.stop)
        r.suite.assert_called_once_with(r.sq, REPO, owner=KEY)
        self.assertEqual(r.state.load(KEY)["sha"], "sha2")

    def test_unchanged_and_ok_does_nothing(self):
        r = SuiteRun(state={"sha": "sha2", "ok": True, "green": "sha2"})
        self.assertIsNone(r.stop)
        r.suite.assert_not_called()
        self.assertEqual(r.removed, [])

    def test_unchanged_and_fail_runs_again_and_passes(self):
        text = "pytest -q: FAIL exit 1 (full log /runs/suite-sandbox--api-1.log)"
        r = SuiteRun(state={"sha": "sha2", "ok": False, "text": text, "green": "sha1"},
                     subjects=["feat: x"])
        self.assertIsNone(r.stop)
        r.suite.assert_called_once_with(r.sq, REPO, owner=KEY)
        self.assertEqual(r.state.saved[-1], (KEY, {"sha": "sha2", "ok": True, "green": "sha2"}))
        self.assertEqual(r.removed, [KEY, KEY])

    def test_unchanged_and_fail_runs_again_and_fails_once(self):
        text = "pytest -q: FAIL exit 1 (full log /runs/suite-sandbox--api-1.log)"
        detail = "the full suite fails on develop:\n" + text + "\nmerged since the last green suite: feat: x"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)),
                     state={"sha": "sha2", "ok": False, "text": text, "green": "sha1"},
                     subjects=["feat: x"])
        self.assertEqual((r.stop.key, r.stop.kind, r.stop.detail), (REPO, "suite_fail", detail))
        r.suite.assert_called_once_with(r.sq, REPO, owner=KEY)
        self.assertEqual(r.state.saved[-1], (KEY, {"sha": "sha2", "ok": False, "green": "sha1"}))

    def test_pass_sets_green(self):
        r = SuiteRun(state={"sha": "sha1", "ok": False, "green": "sha0"})
        self.assertIsNone(r.stop)
        self.assertEqual(r.state.saved[-1], (KEY, {"sha": "sha2", "ok": True, "green": "sha2"}))

    def test_fail_keeps_green_and_names_the_commits_merged_since_it(self):
        text = "pytest -q: FAIL exit 1 (full log /runs/suite-sandbox--api-1.log)"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)),
                     state={"sha": "sha1", "ok": True, "green": "sha1"},
                     subjects=["feat: a", "fix: b"])
        self.assertEqual((r.stop.key, r.stop.kind), (REPO, "suite_fail"))
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\n" + text +
                         "\nmerged since the last green suite: feat: a, fix: b")
        self.assertEqual(r.state.saved[-1], (KEY, {"sha": "sha2", "ok": False, "green": "sha1"}))
        self.assertEqual(r.removed, [KEY, KEY])
        self.assertEqual(r.git.calls[-1], ("/w/.omi/squad/hub/sandbox--api.git",
                                           ("log", "--format=%s", "sha1..sha2"), False))

    def test_first_fail_without_a_green_omits_the_merged_line(self):
        text = "pytest -q: FAIL exit 1"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)))
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\n" + text)
        self.assertIsNone(r.state.load(KEY)["green"])
        self.assertEqual([args for _, args, _ in r.git.calls if args[0] == "log"], [])

    def test_green_gone_from_the_hub_omits_the_merged_line(self):
        text = "pytest -q: FAIL exit 1"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)),
                     state={"sha": "sha1", "ok": True, "green": "sha1"},
                     log="")
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\n" + text)
        self.assertEqual(r.git.calls[-1][2], False)

    def test_infra_error_returns_an_infra_stop_and_stores_nothing(self):
        before = {"sha": "sha1", "ok": True, "green": "sha1"}
        r = SuiteRun(suite=mock.Mock(side_effect=InfraError("docker down")), state=before)
        self.assertEqual((r.stop.key, r.stop.kind, r.stop.detail), (REPO, "infra", "docker down"))
        self.assertEqual(r.state.saved, [])
        self.assertEqual(r.removed, [KEY, KEY])
        r.suite = mock.Mock(return_value=(True, "pytest -q: ok"))
        r.p = dataclasses.replace(r.p, release_suite=SimpleNamespace(full_suite=r.suite))
        self.assertIsNone(suite_use.suite_after_merge(r.p, r.sq, REPO))
        r.suite.assert_called_once_with(r.sq, REPO, owner=KEY)

    def test_a_failed_pre_removal_returns_an_infra_stop_without_running_the_suite(self):
        r = SuiteRun(remove_group=lambda key, n: (_ for _ in ()).throw(InfraError("docker gone")))
        self.assertEqual((r.stop.key, r.stop.kind, r.stop.detail), (REPO, "infra", "docker gone"))
        r.suite.assert_not_called()
        self.assertEqual(r.state.saved, [])

    def test_a_failed_post_removal_warns_and_keeps_the_result(self):
        text = "pytest -q: FAIL exit 1"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)),
                     remove_group=lambda key, n: (_ for _ in ()).throw(InfraError("docker gone")) if n == 2 else None)
        self.assertEqual((r.stop.key, r.stop.kind, r.stop.detail), (REPO, "suite_fail",
                                                                    "the full suite fails on develop:\n" + text))
        self.assertEqual(r.state.saved[-1], (KEY, {"sha": "sha2", "ok": False, "green": None}))
        self.assertEqual(r.warnings.lines, ["the suite containers were not removed: docker gone"])

    def test_a_failed_post_removal_after_an_infra_error_warns_and_keeps_its_message(self):
        r = SuiteRun(suite=mock.Mock(side_effect=InfraError("docker down")),
                     remove_group=lambda key, n: (_ for _ in ()).throw(InfraError("docker gone")) if n == 2 else None)
        self.assertEqual((r.stop.key, r.stop.kind, r.stop.detail), (REPO, "infra", "docker down"))
        self.assertEqual(r.state.saved, [])
        self.assertEqual(r.removed, [KEY, KEY])
        self.assertEqual(r.warnings.lines, ["the suite containers were not removed: docker gone"])

    def test_develop_moving_during_the_suite_counts_for_the_sha_read_first(self):
        git = FakeGit("sha2", ["feat: merged meanwhile"])
        results = iter([(True, "pytest -q: ok"), (True, "pytest -q: ok")])

        def suite(sq, repo, owner):
            result = next(results)
            if git.sha == "sha2":
                git.sha = "sha3"
            return result

        r = SuiteRun(suite=suite, git=git)
        self.assertIsNone(r.stop)
        self.assertEqual(r.suite.call_count, 2)
        self.assertEqual(r.state.load(KEY)["sha"], "sha3")
        self.assertEqual(r.state.load(KEY)["green"], "sha3")

    def test_develop_moves_once_first_fails_second_passes(self):
        git = FakeGit("sha2")
        results = iter([(False, "pytest -q: FAIL exit 1"), (True, "pytest -q: ok")])

        def suite(sq, repo, owner):
            result = next(results)
            if git.sha == "sha2":
                git.sha = "sha3"
            return result

        r = SuiteRun(suite=suite, git=git)
        self.assertIsNone(r.stop)
        self.assertEqual(r.suite.call_count, 2)
        self.assertEqual(r.state.load(KEY)["green"], "sha3")
        self.assertTrue(r.state.load(KEY)["ok"])

    def test_develop_moves_once_first_passes_second_fails(self):
        git = FakeGit("sha2", ["feat: x"])
        results = iter([(True, "pytest -q: ok"), (False, "pytest -q: FAIL exit 1")])

        def suite(sq, repo, owner):
            result = next(results)
            if git.sha == "sha2":
                git.sha = "sha3"
            return result

        r = SuiteRun(suite=suite, git=git)
        self.assertEqual((r.stop.key, r.stop.kind), (REPO, "suite_fail"))
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\npytest -q: FAIL exit 1\n"
                                        "merged since the last green suite: feat: x")
        self.assertEqual(r.suite.call_count, 2)
        self.assertEqual(r.state.load(KEY)["green"], "sha2")

    def test_failing_lines_only_are_reported(self):
        text = "pytest -q: ok (3 s)\nmake lint: ok\npytest -q tests/test_a.py: FAIL exit 1 (full log /runs/x.log)"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)))
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\n"
                                        "pytest -q tests/test_a.py: FAIL exit 1 (full log /runs/x.log)")

    def test_when_no_failing_line_the_whole_text_is_kept(self):
        text = "pytest -q: ok (3 s)"
        r = SuiteRun(suite=mock.Mock(return_value=(False, text)))
        self.assertEqual(r.stop.detail, "the full suite fails on develop:\n" + text)

    def test_held_suite_lock_returns_none_without_running(self):
        r = SuiteRun(lock=FakeMergeLock(held={KEY}))
        self.assertIsNone(r.stop)
        r.suite.assert_not_called()
        self.assertEqual(r.state.saved, [])


if __name__ == "__main__":
    unittest.main()
