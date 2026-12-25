"""gate: each app's verify runs only when it covers one of the task's files; omi-check always runs."""
import dataclasses
import unittest
from pathlib import PurePosixPath
from types import SimpleNamespace

from fake_ports import FakeBoard, FakeContainers, FakeFiles, FakeJobs, FakeState, pipeline_fake_ports
from fake_squad import PipelineBase
from omi_squad.agents.use_cases.dispatch import dispatch
from omi_squad.entry import wiring
from omi_squad.pipeline.domain.dropped_tests import hidden_refusal
from omi_squad.pipeline.use_cases.gate import gate
from omi_squad.shared.domain import naming

REBASED = {"ok": True, "noop": True, "head_sha": "head", "conflicts": []}   # scripted first job result: the rebase


class GateSelectsByFiles(PipelineBase):
    def _run(self, verify):
        sq = dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], verify=verify)])
        dispatch(wiring.agents_ports(sq, self.board), sq, "OMI-2", None, None, None)   # the engineer's branch
        gate(wiring.pipeline_ports(sq, self.board), sq, "OMI-2")
        calls = [argv for _, argv in self.fake.calls if "gate_job.py" in " ".join(argv) and "verify" in argv]
        return sq, [argv[argv.index("--") + 1] for argv in calls]

    def test_gate_runs_only_commands_covering_task_files(self):
        sq, cmds = self._run([{"run": "echo test-api", "paths": ["a.go"]}, {"run": "echo test-web", "paths": ["web"]},
                              "echo always"])
        self.assertEqual([c.split(" ")[-1] for c in cmds[:2]], ["test-api", "always"])
        self.assertEqual(len(cmds), 3)   # then omi-check
        self.assertIn("skipped: echo test-web", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_gate_with_no_matching_command_still_runs_the_checker(self):
        sq, cmds = self._run([{"run": "echo test-web", "paths": ["web"]}])
        self.assertEqual(len(cmds), 1)
        self.assertEqual(cmds[0], "python3 /opt/omi/omi-lint/scripts/omi-check.py --root /ws")


class GateRefusesDroppedTests(unittest.TestCase):
    def _gate(self, body, counts=None, findings=(), state=None, verify_results=None):
        # Catches: a branch deleting tests passing the gate because the remaining suite is green (OMI-330).
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": body,
                                "files": [{"path": "a.go"}]}, findings=list(findings))
        if counts is None:
            counts = {"ok": True, "removed": 5, "added": 0,
                      "files": [{"path": "a_test.go", "removed": 5, "added": 0}]}
        if verify_results is None:
            verify_results = [{"ok": True, "exit": 0, "tail": ""}]
        jobs = FakeJobs(job_results=[REBASED, {"ok": True}, counts] + verify_results)
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents,
                                                        state=state or FakeState()),
                                    repos=SimpleNamespace(repo_of=lambda path: "sandbox/api"))
        ok, text, outside, _stop = gate(ports, sq, "OMI-2")
        return ok, text, outside, jobs, runs

    def test_net_test_loss_refuses_and_no_verify_runs(self):
        ok, text, outside, jobs, runs = self._gate("build it")
        self.assertFalse(ok)
        self.assertEqual(outside, [])
        self.assertTrue(text.startswith("The gate refused the change: it removes 5 test definitions and adds 0."))
        self.assertIn("- a_test.go: -5 +0", text)
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("tests: FAIL -5 +0, asserts -0 +0, duplicates 0", runs.read("OMI-2", "summary.md"))

    def test_marker_in_body_passes_to_verify(self):
        ok, _, _, jobs, runs = self._gate("build it\n\n**Tests:** may drop (feature removed)")
        self.assertTrue(ok)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("tests: ok -5 +0, asserts -0 +0, duplicates 0", runs.read("OMI-2", "summary.md"))

    def test_duplicate_refuses_with_new_summary(self):
        # Catches: a copied test failing the gate silently, or the summary not naming asserts/duplicates.
        counts = {"ok": True, "removed": 0, "added": 1, "asserts_removed": 0, "asserts_added": 2,
                  "duplicates": [{"path": "tests/test_a.py", "test": "test_b", "copy_of": "test_a"}],
                  "files": [{"path": "tests/test_a.py", "removed": 0, "added": 1,
                             "asserts_removed": 0, "asserts_added": 2}]}
        ok, text, outside, jobs, runs = self._gate("build it", counts)
        self.assertFalse(ok)
        self.assertTrue(text.startswith("The gate refused the change:\n"), text)
        self.assertIn("- tests/test_a.py: test_b duplicates test_a", text)
        self.assertIn("Remove or change each duplicate test.", text)
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("tests: FAIL -0 +1, asserts -0 +2, duplicates 1", runs.read("OMI-2", "summary.md"))

    def test_duplicate_with_marker_passes(self):
        counts = {"ok": True, "removed": 0, "added": 1, "asserts_removed": 0, "asserts_added": 2,
                  "duplicates": [{"path": "tests/test_a.py", "test": "test_b", "copy_of": "test_a"}],
                  "files": [{"path": "tests/test_a.py", "removed": 0, "added": 1,
                             "asserts_removed": 0, "asserts_added": 2}]}
        ok, _, _, jobs, runs = self._gate("build it\n\n**Tests:** may drop (feature removed)", counts)
        self.assertTrue(ok)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("tests: ok -0 +1, asserts -0 +2, duplicates 1", runs.read("OMI-2", "summary.md"))

    def test_empty_branch_refuses_with_no_outside_paths(self):
        # Catches: an empty branch reported as a scope stop for main, or going on to the tests.
        runs = FakeFiles(runs={"OMI-2": {}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": "", "files": [{"path": "a.go"}]})
        jobs = FakeJobs(job_results=[REBASED, {"ok": False, "outside": [], "empty": True}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents)
        ok, text, outside, stop = gate(ports, sq, "OMI-2")
        self.assertEqual((ok, outside, stop), (False, [], None))
        self.assertTrue(text.startswith("The gate refused the change: no changes on the branch."), text)
        self.assertIn("Commit", text)
        self.assertIn("BLOCKED", text)
        self.assertEqual(len(jobs.job_calls), 2)
        self.assertIn("scope: FAIL no changes on the branch", runs.read("OMI-2", "summary.md"))

    def _hidden_counts(self):
        return {"ok": True, "removed": 0, "added": 1,
                "hidden_tests": [{"path": "tests/test_x.py", "test": "test_c", "line": 12}],
                "files": [{"path": "tests/test_x.py", "removed": 0, "added": 1}]}

    def test_hidden_test_refuses_and_no_verify_runs(self):
        # Catches: a test pytest cannot collect passing the gate as if it ran.
        ok, text, outside, jobs, runs = self._gate("build it", self._hidden_counts())
        self.assertFalse(ok)
        self.assertEqual(outside, [])
        self.assertEqual(text, hidden_refusal(self._hidden_counts()["hidden_tests"]))
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("hidden tests: FAIL 1", runs.read("OMI-2", "summary.md"))

    def test_hidden_test_refused_despite_may_drop_marker(self):
        ok, text, _, _, _ = self._gate("build it\n\n**Tests:** may drop (feature removed)", self._hidden_counts())
        self.assertFalse(ok)
        self.assertIn("pytest cannot collect", text)

    def test_no_hidden_tests_records_ok(self):
        _, _, _, _, runs = self._gate("build it\n\n**Tests:** may drop (feature removed)")
        self.assertIn("hidden tests: ok", runs.read("OMI-2", "summary.md"))

    def _comment_counts(self):
        return {"ok": True, "removed": 0, "added": 0, "comments_removed": 3, "comments_added": 1,
                "shortcuts_removed": 1, "shortcuts_added": 0,
                "comment_files": {"a.go": {"comments_removed": 3, "comments_added": 1}}, "files": []}

    def test_gate_refuses_lost_comments(self):
        # Catches: comments and shortcut: markers lost in a move passing the gate.
        ok, text, outside, jobs, runs = self._gate("build it", self._comment_counts())
        self.assertFalse(ok)
        self.assertEqual(outside, [])
        self.assertTrue(text.startswith("The gate refused the change: it removes 3 comment or docstring lines"))
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("comments: FAIL -3 +1, shortcuts -1 +0", runs.read("OMI-2", "summary.md"))

    def test_gate_allows_comment_loss_with_marker(self):
        ok, _, _, jobs, runs = self._gate("build it\n\n**Comments:** may drop (dead code removed)",
                                          self._comment_counts())
        self.assertTrue(ok)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("comments: ok -3 +1, shortcuts -1 +0", runs.read("OMI-2", "summary.md"))

    def test_assertion_loss_refuses(self):
        # Catches: an assertion dropped behind an equal definition count passing the gate.
        counts = {"ok": True, "removed": 1, "added": 1, "asserts_removed": 3, "asserts_added": 1,
                  "duplicates": [],
                  "files": [{"path": "tests/test_a.py", "removed": 1, "added": 1,
                             "asserts_removed": 3, "asserts_added": 1}]}
        ok, text, _, _, runs = self._gate("build it", counts)
        self.assertFalse(ok)
        self.assertTrue(text.startswith("The gate refused the change:\n"), text)
        self.assertIn("It removes 3 assertion lines and adds 1.", text)
        self.assertIn("tests: FAIL -1 +1, asserts -3 +1, duplicates 0", runs.read("OMI-2", "summary.md"))

    def _assert_counts(self, path):
        return {"ok": True, "removed": 1, "added": 1, "asserts_removed": 3, "asserts_added": 1,
                "duplicates": [],
                "files": [{"path": path, "removed": 1, "added": 1,
                           "asserts_removed": 3, "asserts_added": 1}]}

    def test_planned_finding_excuses_comment_loss(self):
        # Catches: a task told to fix a finding by deleting a comment refused at the gate (OMI-532).
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"}]
        counts = {"ok": True, "removed": 0, "added": 0, "comments_removed": 3, "comments_added": 1,
                  "shortcuts_removed": 0, "shortcuts_added": 0,
                  "comment_files": {"a.go": {"comments_removed": 3, "comments_added": 1}}, "files": []}
        ok, _, _, jobs, runs = self._gate("build it", counts, planned)
        self.assertTrue(ok)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("comments: ok -3 +1, shortcuts -0 +0, excused by findings: a.go",
                      runs.read("OMI-2", "summary.md"))

    def test_two_findings_on_one_file_name_it_once(self):
        # Catches: two findings on one file naming it twice in the excused suffix.
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"},
                   {"key": "F-2", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"}]
        counts = {"ok": True, "removed": 0, "added": 0, "comments_removed": 3, "comments_added": 1,
                  "shortcuts_removed": 0, "shortcuts_added": 0,
                  "comment_files": {"a.go": {"comments_removed": 3, "comments_added": 1}}, "files": []}
        ok, _, _, _, runs = self._gate("build it", counts, planned)
        self.assertTrue(ok)
        summary = runs.read("OMI-2", "summary.md")
        self.assertEqual(summary.count("excused by findings: a.go"), 2)   # tests: and comments: lines
        self.assertNotIn("a.go, a.go", summary)

    def test_finding_for_another_item_does_not_excuse(self):
        # Catches: any planned finding's file excusing a loss, without fixed_by this task.
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-9", "file": "a.go"}]
        ok, text, _, jobs, runs = self._gate("build it", self._comment_counts(), planned)
        self.assertFalse(ok)
        self.assertTrue(text.startswith("The gate refused the change: it removes 3 comment or docstring lines"))
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("comments: FAIL -3 +1, shortcuts -1 +0", runs.read("OMI-2", "summary.md"))

    def test_planned_finding_excuses_assertion_loss(self):
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "tests/test_a.py"}]
        ok, _, _, jobs, runs = self._gate("build it", self._assert_counts("tests/test_a.py"), planned)
        self.assertTrue(ok)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("tests: ok -1 +1, asserts -3 +1, duplicates 0, excused by findings: tests/test_a.py",
                      runs.read("OMI-2", "summary.md"))

    def _comment_counts_a(self):
        return {"ok": True, "removed": 0, "added": 0, "comments_removed": 3, "comments_added": 1,
                "shortcuts_removed": 0, "shortcuts_added": 0,
                "comment_files": {"a.go": {"comments_removed": 3, "comments_added": 1}}, "files": []}

    def test_gate_that_fails_verify_saves_excused_files(self):
        # Catches: a gate the finding's fix round reached but verify failed losing the excuse, so the
        # next gate (finding no longer planned) refuses the comment deletion it asked for.
        state = FakeState()
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"}]
        ok, text, _, _, _ = self._gate("build it", self._comment_counts_a(), planned,
                                       state=state, verify_results=[{"ok": False, "exit": 1, "tail": "boom"}])
        self.assertFalse(ok)
        self.assertIn("exited 1", text)
        self.assertEqual(state.load("OMI-2")["excused_files"], ["a.go"])

    def test_second_gate_without_planned_finding_lets_saved_loss_pass(self):
        # Catches: collect dismissing the fixed finding (or fix_round releasing it at max_attempts)
        # before a later gate, the next gate refusing the loss the finding asked for.
        state = FakeState()
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"}]
        ok, _, _, _, _ = self._gate("build it", self._comment_counts_a(), planned,
                                    state=state, verify_results=[{"ok": False, "exit": 1, "tail": "boom"}])
        self.assertFalse(ok)
        ok, _, _, jobs, runs = self._gate("build it", self._comment_counts_a(), [],
                                          state=state, verify_results=[{"ok": True, "exit": 0, "tail": ""}])
        self.assertTrue(ok)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("comments: ok -3 +1, shortcuts -0 +0, excused by findings: a.go",
                      runs.read("OMI-2", "summary.md"))
        self.assertEqual(state.load("OMI-2")["excused_files"], ["a.go"])

    def test_no_planned_finding_and_no_saved_list_refuses(self):
        # Catches: any saved/absent excuse passing a loss no finding ever asked for (a finding
        # skipped or released before the first gate is never excused).
        ok, text, _, jobs, runs = self._gate("build it", self._comment_counts_a(), [])
        self.assertFalse(ok)
        self.assertTrue(text.startswith("The gate refused the change: it removes 3 comment or docstring lines"))
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("comments: FAIL -3 +1, shortcuts -0 +0", runs.read("OMI-2", "summary.md"))

    def test_later_finding_on_b_go_joins_saved_a_go_in_order(self):
        # Catches: union losing order or duplicates, or a later planned finding replacing the saved list.
        state = FakeState()
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"}]
        self._gate("build it", self._comment_counts_a(), planned, state=state)
        self.assertEqual(state.load("OMI-2")["excused_files"], ["a.go"])
        later = [{"key": "F-2", "status": "planned", "fixed_by": "OMI-2", "file": "b.go"}]
        counts_b = {"ok": True, "removed": 0, "added": 0, "comments_removed": 3, "comments_added": 1,
                    "shortcuts_removed": 0, "shortcuts_added": 0,
                    "comment_files": {"a.go": {"comments_removed": 3, "comments_added": 1},
                                      "b.go": {"comments_removed": 3, "comments_added": 1}}, "files": []}
        ok, _, _, _, runs = self._gate("build it", counts_b, later, state=state)
        self.assertTrue(ok)
        self.assertEqual(state.load("OMI-2")["excused_files"], ["a.go", "b.go"])
        self.assertIn("excused by findings: a.go, b.go", runs.read("OMI-2", "summary.md"))

    def _gate_direct(self, findings, job_results, state):
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": "build it",
                                "files": [{"path": "a.go"}, {"path": "b.go"}]},
                          findings=list(findings))
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        jobs = FakeJobs(job_results=job_results)
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents,
                                                        state=state),
                                    repos=SimpleNamespace(repo_of=lambda path: "sandbox/api"))
        return gate(ports, sq, "OMI-2")

    def test_rebase_conflict_saves_excused_files(self):
        # Catches: a gate stopped on a rebase conflict losing the excuse, so the next gate refuses
        # the comment deletion the finding asked for.
        state = FakeState()
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"}]
        ok, text, outside, _stop = self._gate_direct(
            planned, [{"ok": False, "noop": False, "head_sha": "head", "conflicts": ["a.go"]}], state)
        self.assertFalse(ok)
        self.assertEqual((outside, _stop), ([], None))
        self.assertIn("- a.go", text)
        self.assertEqual(state.load("OMI-2")["excused_files"], ["a.go"])

    def test_outside_files_saves_excused_files(self):
        # Catches: a gate stopped on a file outside Files losing the excuse, so the next gate refuses
        # the comment deletion the finding asked for.
        state = FakeState()
        planned = [{"key": "F-1", "status": "planned", "fixed_by": "OMI-2", "file": "a.go"}]
        ok, text, outside, _stop = self._gate_direct(
            planned, [REBASED, {"ok": False, "outside": ["outside.go"]}], state)
        self.assertFalse(ok)
        self.assertEqual(outside, ["outside.go"])
        self.assertIn("outside.go", text)
        self.assertEqual(state.load("OMI-2")["excused_files"], ["a.go"])


class GateIgnoresReviewedSha(unittest.TestCase):
    def _gate(self, reviewed_sha):
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": "build it",
                                "files": [{"path": "a.go"}]})
        head = "abcdef1234567890"
        jobs = FakeJobs(prepared={"base_sha": "base", "head_sha": head},
                        job_results=[{**REBASED, "head_sha": head},
                                     {"ok": True},
                                     {"ok": True, "removed": 0, "added": 0, "files": []},
                                     {"ok": True, "exit": 0, "tail": ""}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        state = FakeState(states={"OMI-2": {"reviewed_sha": reviewed_sha}})
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents,
                                                        state=state),
                                    repos=SimpleNamespace(repo_of=lambda path: "sandbox/api"))
        ok, text, outside, _stop = gate(ports, sq, "OMI-2")
        return ok, text, outside, jobs, runs

    def test_reviewed_sha_equal_to_head_goes_on_to_checks(self):
        # Catches: the "no change needed" path refused at the gate (counted fix rounds to max_attempts
        # for an engineer that correctly committed nothing), as before the refusal existed.
        ok, text, outside, jobs, runs = self._gate("abcdef1234567890")
        self.assertTrue(ok)
        self.assertEqual((text, outside), ("", []))
        self.assertIn("scope: ok", runs.read("OMI-2", "summary.md"))
        self.assertTrue(any(call[2] for call in jobs.job_calls))

    def test_no_reviewed_sha_goes_on_as_today(self):
        ok, text, outside, jobs, runs = self._gate(None)
        self.assertTrue(ok)
        self.assertEqual((text, outside), ("", []))
        self.assertIn("scope: ok", runs.read("OMI-2", "summary.md"))

    def test_different_reviewed_sha_goes_on_as_today(self):
        ok, text, outside, jobs, runs = self._gate("0000000different")
        self.assertTrue(ok)
        self.assertEqual((text, outside), ("", []))
        self.assertIn("scope: ok", runs.read("OMI-2", "summary.md"))


class GateStopsTheOldJob(unittest.TestCase):
    def test_the_container_is_stopped_between_the_claim_and_ensure(self):
        # Catches: a killed command's gate job still running in the container beside the new one.
        events = []

        class Containers(FakeContainers):
            def ensure(self, *args, **kwargs):
                events.append("ensure")
                return super().ensure(*args, **kwargs)

            def stop(self, name):
                events.append(f"stop {name}")
                super().stop(name)

        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": "", "files": [{"path": "a.go"}]})
        agents = SimpleNamespace(claim=lambda kind, key: events.append("claim"),
                                 release=lambda slot: events.append("release"))
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = pipeline_fake_ports(board=board, jobs=FakeJobs(job_results=[REBASED, {"empty": True}]),
                                    runs=FakeFiles(runs={"OMI-2": {}}), agents=agents, containers=Containers())
        gate(ports, sq, "OMI-2")
        stop = f"stop {naming.container_name(sq, 'OMI-2', 'gate')}"
        self.assertEqual(events, ["claim", stop, "ensure", stop, "release"])


class GateUncollected(unittest.TestCase):
    def _gate(self, added, verify=None, apps=None, repo="sandbox/api"):
        # Catches: a new test file no verify command collects passing the gate silently (OMI-360).
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": repo, "body": "build it",
                                "files": [{"path": "a.go"}]})
        counts = {"ok": True, "removed": 0, "added": 1, "files": [], "added_test_files": added}
        jobs = FakeJobs(job_results=[REBASED, {"ok": True}, counts, {"ok": True, "exit": 0, "tail": ""},
                                     {"ok": True, "exit": 0, "tail": ""}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        if apps is None:
            apps = [{"path": "sandbox/api", "verify": verify or ["go test ./..."]}]
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=apps)
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents),
                                    repos=SimpleNamespace(repo_of=lambda path: repo))
        ok, text, outside, stop = gate(ports, sq, "OMI-2")
        return ok, text, outside, jobs, runs, stop

    def test_uncollected_new_test_file_stops_not_a_fix_round(self):
        # Catches: the fix needing main's workspace config being sent to the engineer as a gate failure.
        ok, text, outside, jobs, runs, stop = self._gate(["sandbox/api/tests/web/board/x.test.mjs"],
                                                         verify=["node --test sandbox/api/tests/web/*.test.mjs"])
        self.assertFalse(ok)
        self.assertEqual(outside, [])
        self.assertIsNotNone(stop)
        self.assertEqual((stop.kind, stop.detail),
                         ("uncollected", "sandbox/api/tests/web/board/x.test.mjs; add them to a verify command in .omi/omi-setting.json"))
        self.assertIn("uncollected: FAIL sandbox/api/tests/web/board/x.test.mjs", runs.read("OMI-2", "summary.md"))
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))

    def test_nested_app_slash_token_collects_without_stop(self):
        # Catches: an app nested in its repo (omi-framework/omi-board) false-stopping for a file its
        # app-relative slash token does collect, because the app path was never made repo-relative.
        ok, _, outside, jobs, _, stop = self._gate(
            ["omi-board/tests/web/board/x.test.mjs"],
            apps=[{"path": "omi-framework/omi-board",
                   "verify": ["node --test 'tests/web/**/*.test.mjs'"]}],
            repo="omi-framework")
        self.assertTrue(ok)
        self.assertEqual(outside, [])
        self.assertIsNone(stop)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))

    def test_collected_new_test_file_goes_on_to_verify(self):
        ok, _, outside, jobs, _, stop = self._gate(["sandbox/api/tests/web/board/x.test.mjs"],
                                                   verify=["node --test 'sandbox/api/tests/web/**/*.test.mjs'"])
        self.assertTrue(ok)
        self.assertEqual(outside, [])
        self.assertIsNone(stop)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))


class GateSummaryInMemory(unittest.TestCase):
    def test_gate_result_appended_to_summary_through_runs(self):
        # Catches: the gate's result written anywhere but runs/<KEY>/summary.md, or replacing what is there.
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "files": [{"path": "a.go"}]})
        jobs = FakeJobs(job_results=[REBASED, {"ok": False, "outside": ["b.go"]}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop")
        ok, _, outside, _ = gate(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents), sq, "OMI-2")
        self.assertEqual((ok, outside), (False, ["b.go"]))
        self.assertEqual(runs.read("OMI-2", "summary.md"), "# OMI-2 summary\n\n## Gate\n\nrebase: ok\nscope: FAIL b.go\n")


class GateBrowser(unittest.TestCase):
    def _gate(self, files, browser_files=()):
        # Catches: a web task gated in the base image, where the board-page smoke test cannot load
        # the page, and the smoke test passing by skipping instead of running (OMI-361).
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "omi-framework", "body": "build it",
                                "files": [{"path": p} for p in files]})
        counts = {"ok": True, "removed": 0, "added": 0, "files": [], "added_test_files": [],
                  "browser_files": list(browser_files)}
        jobs = FakeJobs(job_results=[REBASED, {"ok": True}, counts,
                                     {"ok": True, "exit": 0, "tail": ""},
                                     {"ok": True, "exit": 0, "tail": ""},
                                     {"ok": True, "exit": 0, "tail": ""},
                                     {"ok": True, "exit": 0, "tail": ""}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        containers = FakeContainers()
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop",
                             apps=[{"path": "omi-framework/omi-board", "verify": ["echo test-board"]}])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, containers=containers, jobs=jobs,
                                                        runs=runs, agents=agents),
                                    repos=SimpleNamespace(repo_of=lambda path: "omi-framework"))
        ok, text, _, _ = gate(ports, sq, "OMI-2")
        return ok, text, jobs, containers, runs

    def test_web_file_gets_browser_image_and_step(self):
        ok, text, jobs, containers, runs = self._gate(
            ["omi-board/scripts/omi_board/web/main.js"],
            browser_files=["omi-board/tests/e2e/web/page_smoke.browser.mjs"])
        self.assertTrue(ok, text)
        self.assertEqual(len(containers.ensured), 1)
        self.assertEqual(containers.ensured[0][5], ("browser",))   # extra=
        cmds = [" ".join(call[2]) for call in jobs.job_calls if "verify" in call[2]]
        self.assertTrue(any("page_smoke.browser.mjs" in c and "OMI_GATE_BROWSER=1" in c for c in cmds), cmds)
        self.assertIn("gate-browser-omi--board-tests-e2e-web-page_smoke.log", "\n".join(cmds))

    def test_two_browser_files_write_two_logs(self):
        # Catches: two browser files sharing one gate log, so the engineer text points at the wrong output (F-140).
        ok, text, jobs, _, _ = self._gate(
            ["omi-board/scripts/omi_board/web/main.js"],
            browser_files=["omi-board/tests/e2e/web/page_smoke.browser.mjs",
                           "omi-board/tests/e2e/web/board_smoke.browser.mjs"])
        self.assertTrue(ok, text)
        logs = [call[2][call[2].index("--log") + 1] for call in jobs.job_calls if "verify" in call[2]]
        self.assertIn("/runs/OMI-2/gate-browser-omi--board-tests-e2e-web-page_smoke.log", logs)
        self.assertIn("/runs/OMI-2/gate-browser-omi--board-tests-e2e-web-board_smoke.log", logs)

    def test_web_task_without_browser_files_still_gets_browser_image(self):
        # Catches: the image gated on the presence of a browser file, so a task adding web code
        # before its smoke test exists is gated in the base image anyway.
        ok, text, jobs, containers, _ = self._gate(["omi-board/scripts/omi_board/web/main.js"])
        self.assertTrue(ok, text)
        self.assertEqual(containers.ensured[0][5], ("browser",))

    def test_non_web_task_has_no_browser_extra_or_step(self):
        ok, text, jobs, containers, _ = self._gate(
            ["omi-board/scripts/omi_board/items/a.py"],
            browser_files=["omi-board/tests/e2e/web/page_smoke.browser.mjs"])
        self.assertTrue(ok, text)
        self.assertEqual(containers.ensured[0][5], ())
        cmds = [" ".join(call[2]) for call in jobs.job_calls]
        self.assertFalse(any("browser.mjs" in c or "OMI_GATE_BROWSER" in c for c in cmds), cmds)

    def test_browser_step_taken_from_the_real_tests_job_output(self):
        # Catches: the gate running a browser step only because a fake counts dict carried
        # browser_files by hand. The counts below carry the same keys the real gate_job `tests`
        # output carries (asserted in test_gate_job.py's
        # test_tests_command_reports_browser_files_on_branch), so a job that stops reporting
        # browser_files fails there, and the gate's reading of it fails here.
        counts = {"ok": True, "removed": 0, "added": 0, "files": [], "added_test_files": [],
                  "browser_files": ["omi-board/tests/e2e/web/page_smoke.browser.mjs"]}
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "omi-framework", "body": "build it",
                                "files": [{"path": "omi-board/scripts/omi_board/web/main.js"}]})
        jobs = FakeJobs(job_results=[REBASED, {"ok": True}, counts,
                                     {"ok": True, "exit": 0, "tail": ""},
                                     {"ok": True, "exit": 0, "tail": ""},
                                     {"ok": True, "exit": 0, "tail": ""}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        containers = FakeContainers()
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop",
                             apps=[{"path": "omi-framework/omi-board", "verify": ["echo test-board"]}])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, containers=containers, jobs=jobs,
                                                        runs=runs, agents=agents),
                                    repos=SimpleNamespace(repo_of=lambda path: "omi-framework"))
        ok, text, _, _ = gate(ports, sq, "OMI-2")
        self.assertTrue(ok, text)
        self.assertEqual(containers.ensured[0][5], ("browser",))
        cmds = [" ".join(call[2]) for call in jobs.job_calls if "verify" in call[2]]
        self.assertTrue(any("page_smoke.browser.mjs" in c and "OMI_GATE_BROWSER=1" in c for c in cmds), cmds)
        self.assertIn("gate-browser-omi--board-tests-e2e-web-page_smoke.log", "\n".join(cmds))

    def test_browser_file_outside_selected_app_is_not_run(self):
        # F-138: only browser files under the selected apps' repo-relative paths run; another app's
        # browser file in the same repo must not run for this task.
        ok, text, jobs, containers, _ = self._gate(
            ["omi-board/scripts/omi_board/web/main.js"],
            browser_files=["omi-squad/tests/e2e/web/other.browser.mjs",
                           "omi-board/tests/e2e/web/page_smoke.browser.mjs",
                           "tests/e2e/web/root.browser.mjs"])
        self.assertTrue(ok, text)
        cmds = [" ".join(call[2]) for call in jobs.job_calls if "verify" in call[2]]
        self.assertFalse(any("other.browser.mjs" in c or "root.browser.mjs" in c for c in cmds), cmds)
        self.assertTrue(any("page_smoke.browser.mjs" in c for c in cmds), cmds)

    def test_web_file_still_runs_app_verify_and_the_checker(self):
        ok, text, jobs, _, _ = self._gate(["omi-board/scripts/omi_board/web/main.js"],
                                          browser_files=["omi-board/tests/e2e/web/page_smoke.browser.mjs"])
        self.assertTrue(ok, text)
        cmds = [" ".join(call[2]) for call in jobs.job_calls if "verify" in call[2]]
        self.assertTrue(any("echo test-board" in c for c in cmds), cmds)
        self.assertTrue(any("omi-check" in c for c in cmds), cmds)


class GateRebasesFirst(unittest.TestCase):
    def _gate(self, job_results, prepared=None, state=None):
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": "build it",
                                "files": [{"path": "a.go"}]})
        jobs = FakeJobs(prepared=prepared, job_results=job_results)
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents,
                                                        state=state or FakeState()),
                                    repos=SimpleNamespace(repo_of=lambda path: "sandbox/api"))
        ok, text, outside, stop = gate(ports, sq, "OMI-2")
        return ok, text, outside, stop, jobs, runs

    def test_first_job_call_is_rebase(self):
        # Catches: scope/tests/verify running on the pre-rebase tree, so a check comparing with the
        # current base fails for a task that did nothing wrong.
        _, _, _, _, jobs, _ = self._gate([
            REBASED,
            {"ok": True}, {"ok": True, "removed": 0, "added": 0, "files": []},
            {"ok": True, "exit": 0, "tail": ""}])
        self.assertEqual(jobs.job_calls[0][1], "gate_job")
        self.assertIn("rebase", jobs.job_calls[0][2])
        self.assertEqual(jobs.job_calls[0][2][jobs.job_calls[0][2].index("--repo") + 1], "/ws/sandbox/api")
        self.assertEqual(jobs.job_calls[0][2][jobs.job_calls[0][2].index("--branch") + 1], "task/OMI-2")
        self.assertEqual(jobs.job_calls[0][2][jobs.job_calls[0][2].index("--base") + 1], "develop")

    def test_rebase_conflict_returns_not_ok_without_outside_or_stop(self):
        # Catches: a gate rebase conflict reported as a scope stop for main (or stopping other tasks),
        # or going on to scope/verify on a half-rebased tree.
        containers = FakeContainers(results=[])
        state = FakeState(states={"OMI-2": {"base_sha": "base"}})
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": "build it",
                                "files": [{"path": "a.go"}]})
        jobs = FakeJobs(job_results=[{"ok": False, "noop": False, "head_sha": "head", "conflicts": ["a.go"]}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents,
                                                        state=state, containers=containers),
                                    repos=SimpleNamespace(repo_of=lambda path: "sandbox/api"))
        ok, text, outside, stop = gate(ports, sq, "OMI-2")
        self.assertFalse(ok)
        self.assertEqual(outside, [])
        self.assertIsNone(stop)
        self.assertIn("- a.go", text)
        self.assertIn("task/OMI-2", text)
        self.assertFalse(any("scope" in call[2] or "verify" in call[2] for call in jobs.job_calls))
        self.assertIn("rebase: FAIL a.go", runs.read("OMI-2", "summary.md"))

    def test_gated_sha_is_the_rebase_heads_not_prepare_slots(self):
        # Catches: gated_sha staying the pre-rebase head, so the merge skip-check and later diffs
        # compare against a commit the rebase rewrote.
        state = FakeState()
        ok, _, _, _, _, _ = self._gate([
            {"ok": True, "noop": False, "head_sha": "rebased-head", "conflicts": []},
            {"ok": True}, {"ok": True, "removed": 0, "added": 0, "files": []},
            {"ok": True, "exit": 0, "tail": ""}],
            prepared={"base_sha": "base", "head_sha": "prepared-head"}, state=state)
        self.assertTrue(ok)
        self.assertEqual(state.load("OMI-2")["gated_sha"], "rebased-head")


if __name__ == "__main__":
    unittest.main()
