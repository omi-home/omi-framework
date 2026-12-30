"""gate: rebase, omi-lint on the change, then each app's verify that covers one of the task's files."""
import dataclasses
import unittest
from pathlib import PurePosixPath
from types import SimpleNamespace

from fake_ports import (FakeBoard, FakeContainers, FakeFiles, FakeJobs, FakeRepos, FakeState, lint_payload,
                        pipeline_fake_ports, violation)
from fake_squad import PipelineBase
from omi_squad.agents.use_cases.dispatch import dispatch
from omi_squad.entry import wiring
from omi_squad.pipeline.use_cases.gate import gate
from omi_squad.shared.domain import naming

REBASED = {"ok": True, "noop": True, "head_sha": "head", "conflicts": []}   # scripted first job result: the rebase
CHANGED = {"empty": False, "patch_id": "patch", "browser_files": []}        # the second: the change's facts
PASSED = {"ok": True, "exit": 0, "seconds": 0, "tail": ""}
SCOPE = violation("scope", "b.go", "is outside the task's Files")
LOST = violation("lost-tests", "a_test.go", "loses 5 test definitions (-5 +0)")
COMMENT = violation("lost-comments", "a.go", "loses 1 comment or docstring lines (-1 +0)")
COMMENT_LINE = "a.go: [lost-comments] loses 1 comment or docstring lines (-1 +0) → fix it"
UNCOLLECTED = violation("uncollected-test", "tests/web/x.test.mjs", "is run by no verify command")


class GateRun:
    """One `gate` of OMI-2 on fakes. `events` is the order of the agents, container and job calls."""

    def __init__(self, job_results, files=("a.go",), repo="sandbox/api", app="sandbox/api",
                 verify=("echo test-app",), state=None):
        self.events = events = []
        self.runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        self.state = FakeState(states={"OMI-2": {"base_sha": "base", **(state or {})}})
        self.jobs = FakeJobs(prepared={"base_sha": "base", "head_sha": "prepared-head"}, job_results=job_results)

        class Containers(FakeContainers):
            def ensure(self, *args, **kwargs):
                events.append("ensure")
                return super().ensure(*args, **kwargs)

            def stop(self, name):
                events.append(f"stop {name}")
                super().stop(name)

        class Jobs:
            prepare_slot = self.jobs.prepare_slot

            @staticmethod
            def job(name, job_name, *args):
                events.append(args[0])
                return self.jobs.job(name, job_name, *args)

        self.containers = Containers()
        agents = SimpleNamespace(claim=lambda kind, key: events.append("claim"),
                                 release=lambda slot: events.append("release"),
                                 write_lint_task=lambda key: events.append(f"write_lint_task {key}"))
        board = FakeBoard(item={"key": "OMI-2", "repo": repo, "body": "", "files": [{"path": f} for f in files]})
        self.sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop",
                                  apps=[{"path": app, "verify": list(verify)}])
        ports = dataclasses.replace(
            pipeline_fake_ports(board=board, containers=self.containers, jobs=Jobs, runs=self.runs, agents=agents,
                                state=self.state), repos=FakeRepos(repo))
        self.ok, self.text, self.outside, self.stop = gate(ports, self.sq, "OMI-2")
        self.summary = self.runs.read("OMI-2", "summary.md")
        self.commands = [args[args.index("--") + 1] for _, _, args in self.jobs.job_calls if args[0] == "verify"]
        self.logs = [args[args.index("--log") + 1] for _, _, args in self.jobs.job_calls if args[0] == "verify"]


def judged(payload, **kwargs):
    """A gate whose omi-lint answers `payload`."""
    return GateRun([REBASED, CHANGED, payload, PASSED], **kwargs)


class GateSelectsByFiles(PipelineBase):
    def _run(self, verify):
        sq = dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], verify=verify)])
        dispatch(wiring.agents_ports(sq, self.board), sq, "OMI-2", None, None, None)   # the engineer's branch
        before = len(self.fake.calls)   # the engineer's run ends with the same lint job
        gate(wiring.pipeline_ports(sq, self.board), sq, "OMI-2")
        gate_jobs = [argv for _, argv in self.fake.calls[before:] if "gate_job.py" in " ".join(argv)]
        self.assertEqual(sum("lint" in argv for argv in gate_jobs), 1)
        return [argv[argv.index("--") + 1] for argv in gate_jobs if "verify" in argv]

    def test_gate_runs_only_commands_covering_task_files(self):
        cmds = self._run([{"run": "echo test-api", "paths": ["a.go"]}, {"run": "echo test-web", "paths": ["web"]},
                          "echo always"])
        self.assertEqual(cmds, ["echo test-api", "echo always"])
        self.assertIn("skipped: echo test-web", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_gate_with_no_matching_command_still_runs_omi_lint(self):
        self.assertEqual(self._run([{"run": "echo test-web", "paths": ["web"]}]), [])


class GateRelated(unittest.TestCase):
    VERIFY = [{"run": "pytest -q", "related": {"run": "pytest -q {tests}", "match": "tests/**/test_*.py"}}]

    def _gate(self, *results, files=("tests/test_a.py",), verify=None, change=None):
        return GateRun([REBASED, {**CHANGED, **(change or {})}, lint_payload(), *results],
                       files=files, verify=verify or self.VERIFY)

    def test_no_related_runs_the_whole_command(self):
        run = self._gate(PASSED, verify=("pytest -q",))
        self.assertEqual((run.ok, run.commands), (True, ["pytest -q"]))

    def test_only_the_task_tests_run_and_the_log_name_stays(self):
        run = self._gate(PASSED, files=("tests/test_a.py", "tests/sub/test_b.py", "other.py"),
                         change={"files": ["tests/test_a.py", "tests/sub/test_b.py", "other.py"], "deleted": []})
        self.assertEqual(run.commands, ["pytest -q tests/sub/test_b.py tests/test_a.py"])
        self.assertEqual(run.logs, ["/runs/OMI-2/gate-sandbox--api-1.log"])
        self.assertIn("pytest -q tests/sub/test_b.py tests/test_a.py: ok (0 s)", run.summary)

    def test_no_matching_tests_runs_nothing(self):
        run = self._gate(files=("other.py",), change={"files": ["other.py"], "deleted": []})
        self.assertEqual((run.ok, run.commands), (True, []))
        self.assertIn("no related tests: pytest -q", run.summary)

    def test_a_tests_helper_in_the_change_runs_the_whole_command(self):
        run = self._gate(PASSED, change={"files": ["tests/conftest.py"], "deleted": []})
        self.assertEqual(run.commands, ["pytest -q"])

    def test_a_failed_related_command_goes_to_the_engineer(self):
        run = self._gate({"ok": False, "exit": 2, "seconds": 0, "tail": "boom"})
        self.assertEqual((run.ok, run.outside, run.stop), (False, [], None))
        self.assertIn("`pytest -q tests/test_a.py` exited 2", run.text)
        self.assertIn("boom", run.text)
        self.assertIsNone(run.state.load("OMI-2")["gated_sha"])

    def test_coverage_stays_with_the_related_command(self):
        verify = [dict(self.VERIFY[0], coverage="c.out")]
        run = self._gate(PASSED, {"untested": [], "error": None}, verify=verify)
        self.assertEqual(run.jobs.job_calls[3][2][-4:], ("--coverage", "c.out", "--", "pytest -q tests/test_a.py"))


class GateLint(unittest.TestCase):
    def test_scope_violations_and_auto_files_are_outside(self):
        # Catches: a changed file outside Files sent to the engineer, or the test files beside it forgotten.
        run = judged(lint_payload(SCOPE, LOST, auto_scope=["p/tests/test_a.py"]))
        self.assertEqual((run.ok, run.outside, run.stop), (False, ["b.go", "p/tests/test_a.py"], None))
        self.assertIn("- b.go\n- p/tests/test_a.py\n", run.text)
        self.assertIn("lint: FAIL 2\nb.go: [scope] is outside the task's Files → fix it\na_test.go: [lost-tests]",
                      run.summary)

    def test_auto_files_alone_are_outside(self):
        # Catches: a test file outside Files merged without being added to the task and locked.
        run = judged(lint_payload(auto_scope=["p/tests/test_a.py"]))
        self.assertEqual((run.ok, run.outside, run.stop), (False, ["p/tests/test_a.py"], None))
        self.assertIn("tests or docs outside Files: p/tests/test_a.py", run.summary)

    def test_auto_files_come_before_an_uncollected_test(self):
        # Catches: a new test file outside Files stopping for main before it is added to the task.
        run = judged(lint_payload(UNCOLLECTED, auto_scope=["tests/web/x.test.mjs"]))
        self.assertEqual((run.outside, run.stop), (["tests/web/x.test.mjs"], None))

    def test_any_other_violation_goes_to_the_engineer(self):
        # Catches: lost tests passing the gate because the remaining suite is green (OMI-330), or the engineer told
        # to fix the uncollected file, which only main can.
        run = judged(lint_payload(LOST, UNCOLLECTED))
        self.assertEqual((run.ok, run.outside, run.stop), (False, [], None))
        self.assertEqual(run.text, "The gate refused the change:\n"
                                   "- a_test.go: [lost-tests] loses 5 test definitions (-5 +0) → fix it\n"
                                   "Fix them and commit.")
        self.assertIn("lint: FAIL 2", run.summary)

    def test_only_uncollected_tests_stop_for_main(self):
        # Catches: the fix needing main's workspace config being sent to the engineer as a gate failure (OMI-360).
        run = judged(lint_payload(UNCOLLECTED))
        self.assertEqual((run.ok, run.outside), (False, []))
        self.assertEqual((run.stop.kind, run.stop.detail),
                         ("uncollected", "tests/web/x.test.mjs; add them to a verify command in .omi/omi-setting.json"))
        self.assertIn("lint: FAIL 1\ntests/web/x.test.mjs: [uncollected-test]", run.summary)

    def test_new_tree_violation_refuses_in_block_and_passes_in_warn(self):
        new = [violation("layout", "a.go")]
        blocked = judged(lint_payload(new=new))
        self.assertEqual((blocked.ok, blocked.text.splitlines()[1]), (False, "- a.go: [layout] is wrong → fix it"))
        self.assertTrue(judged(lint_payload(new=new, mode="warn")).ok)

    def test_the_linters_last_lines_end_the_text_and_the_summary(self):
        # Catches: the engineer and main told that a linter failed, without what it said.
        linters = violation("linters", "api", "`ruff` exited 1")
        block = "Last lines of the linters:\n```\na.py:1: unused\n```"
        for payload in (lint_payload(linters, linter_output="a.py:1: unused"),
                        lint_payload(linters, SCOPE, linter_output="a.py:1: unused"),
                        lint_payload(linters, auto_scope=["p/tests/test_a.py"], linter_output="a.py:1: unused")):
            run = judged(payload)
            self.assertTrue(run.text.endswith(f"commit.\n{block}"), run.text)
            self.assertTrue(run.summary.endswith(f"{block}\n"), run.summary)
        run = judged(lint_payload(LOST))
        self.assertNotIn("Last lines of the linters", run.text + run.summary)

    def test_no_verify_runs_after_a_violation(self):
        for payload in (lint_payload(SCOPE), lint_payload(auto_scope=["p/docs/x.md"]), lint_payload(LOST),
                        lint_payload(UNCOLLECTED)):
            with self.subTest(payload=payload):
                self.assertEqual(judged(payload).commands, [])

    def test_lint_runs_after_rebase_and_before_verify(self):
        # Catches: the change judged on the pre-rebase tree, or a long suite run before a cheap refusal.
        run = judged(lint_payload())
        self.assertTrue(run.ok, run.text)
        self.assertEqual([e for e in run.events if e in ("rebase", "change", "lint", "verify")],
                         ["rebase", "change", "lint", "verify"])
        self.assertEqual(run.jobs.job_calls[2][1:],
                         ("gate_job", ("lint", "--root", "/ws", "--task", "/runs/OMI-2/lint.json")))

    def test_lint_task_is_written_before_the_rebase(self):
        # Catches: a gate stopped on a rebase conflict losing the files a finding excuses, or omi-lint judging
        # by the Files the packet was built with.
        run = GateRun([{"ok": False, "noop": False, "head_sha": "head", "conflicts": ["a.go"]}])
        self.assertLess(run.events.index("write_lint_task OMI-2"), run.events.index("rebase"))

    def test_empty_branch_refuses_with_no_outside_paths(self):
        # Catches: an empty branch reported as a scope stop for main, or going on to omi-lint.
        run = GateRun([REBASED, {**CHANGED, "empty": True, "patch_id": None}])
        self.assertEqual((run.ok, run.outside, run.stop), (False, [], None))
        self.assertTrue(run.text.startswith("The gate refused the change: no changes on the branch."), run.text)
        self.assertIn("Commit", run.text)
        self.assertIn("BLOCKED", run.text)
        self.assertEqual(len(run.jobs.job_calls), 2)
        self.assertIn("change: FAIL no changes on the branch", run.summary)

    def test_summary_of_a_passed_gate(self):
        # Catches: the gate's result written anywhere but runs/<KEY>/summary.md, replacing what is there, or a
        # rule group that is off read as checked.
        self.assertEqual(judged(lint_payload(off=["architecture"])).summary,
                         "# OMI-2 summary\n\n## Gate\n\nrebase: ok\nlint: ok\narchitecture: off\n"
                         "echo test-app: ok (0 s)\n\n")

    def test_passed_gate_keeps_the_lint_groups(self):
        # Catches: the review request with nothing to name, or a refused gate's groups kept for the next review.
        clean = [{"group": "scope", "checks": "files outside the task's Files"}]
        run = judged(lint_payload(clean=clean, off=["linters"]))
        self.assertEqual(run.state.load("OMI-2")["lint_groups"], {"clean": clean, "off": ["linters"]})
        self.assertNotIn("lint_groups", judged(lint_payload(LOST, clean=clean)).state.load("OMI-2"))

    def test_excused_lost_comment_is_kept_and_in_the_summary(self):
        # Catches: a comment removed with a Ruling line hidden from the reviewer, or an omi-lint from before
        # `ruled` breaking the gate.
        run = judged(lint_payload(ruled=[COMMENT]))
        self.assertTrue(run.ok, run.text)
        self.assertEqual(run.state.load("OMI-2")["ruled_comments"], [COMMENT_LINE])
        self.assertIn(f"lint: ok\n{COMMENT_LINE} (explained by a Ruling line)\n", run.summary)
        self.assertEqual(judged(lint_payload()).state.load("OMI-2")["ruled_comments"], [])

    def test_excused_scope_file_still_stops_for_main(self):
        # Catches: a file outside Files that the report explains passing the gate, so main never widens Files.
        run = judged(lint_payload(SCOPE, ruled=[SCOPE]))
        self.assertEqual((run.ok, run.outside, run.stop), (False, ["b.go"], None))
        self.assertEqual(run.commands, [])

    def test_payload_without_clean_still_passes(self):
        # Catches: an omi-lint from before `clean` breaking every gate.
        run = judged(lint_payload())
        self.assertTrue(run.ok, run.text)
        self.assertEqual(run.state.load("OMI-2")["lint_groups"], {"clean": [], "off": []})


class GateUntested(unittest.TestCase):
    COVERED = ({"run": "go test", "coverage": "c.out"},)
    PLACE = violation("untested-lines", "a.go", "no test runs line 3", line=3)

    def _gate(self, *results, verify=COVERED, **kwargs):
        return GateRun([REBASED, CHANGED, lint_payload(), *results], verify=verify, **kwargs)

    def test_untested_place_is_in_the_summary_and_the_gate_passes(self):
        run = self._gate(PASSED, {"untested": [self.PLACE], "error": None})
        self.assertEqual((run.ok, run.text), (True, ""))
        self.assertIn("go test: ok (0 s)\n\na.go:3: [untested-lines] no test runs line 3 → fix it\n", run.summary)
        self.assertEqual(run.state.load("OMI-2")["untested"], [self.PLACE])
        self.assertEqual(run.jobs.job_calls[3][2][-2:], ("--", "go test"))
        self.assertEqual(run.jobs.job_calls[3][2][-4:-2], ("--coverage", "c.out"))
        self.assertEqual(run.jobs.job_calls[4][2],
                         ("untested", "--root", "/ws", "--task", "/runs/OMI-2/lint.json", "--app", "sandbox/api",
                          "--coverage", "/ws/sandbox/api/c.out"))

    def test_unchecked_app_is_named_and_the_gate_passes(self):
        run = self._gate(PASSED, {"untested": [], "error": "omi-lint: boom"})
        self.assertTrue(run.ok, run.text)
        self.assertIn("untested-lines: not checked for sandbox/api: omi-lint: boom", run.summary)

    def test_each_gate_starts_a_fresh_list(self):
        # Catches: the review naming places of an earlier gate that a fix has since covered.
        run = self._gate(PASSED, verify=("echo test-app",), state={"untested": [self.PLACE]})
        self.assertEqual(run.state.load("OMI-2")["untested"], [])

    def test_a_command_without_coverage_runs_no_untested(self):
        run = self._gate(PASSED, verify=("echo test-app",))
        self.assertNotIn("untested", run.events)
        self.assertNotIn("--coverage", run.jobs.job_calls[3][2])

    def test_a_failed_verify_runs_no_untested(self):
        # Catches: a report on the coverage of a suite that failed, or did not finish.
        run = self._gate({"ok": False, "exit": 1, "seconds": 0, "tail": "boom"})
        self.assertFalse(run.ok)
        self.assertNotIn("untested", run.events)


class GateTime(unittest.TestCase):
    def test_summary_shows_the_time_of_each_command(self):
        run = GateRun([REBASED, CHANGED, lint_payload(), {**PASSED, "seconds": 7}])
        self.assertTrue(run.ok, run.text)
        self.assertIn("echo test-app: ok (7 s)", run.summary)

    def test_a_slow_gate_is_named_and_still_passes(self):
        run = GateRun([REBASED, CHANGED, lint_payload(), {**PASSED, "seconds": 200},
                       {**PASSED, "seconds": 150}], verify=("echo one", "echo two"))
        self.assertTrue(run.ok, run.text)
        self.assertIn("slow gate: 350 s, above 300 s", run.summary)

    def test_a_gate_at_300_seconds_is_not_slow(self):
        run = GateRun([REBASED, CHANGED, lint_payload(), {**PASSED, "seconds": 300}])
        self.assertTrue(run.ok, run.text)
        self.assertNotIn("slow gate", run.summary)

    def test_a_failed_slow_gate_is_named_and_still_fails(self):
        run = GateRun([REBASED, CHANGED, lint_payload(),
                       {"ok": False, "exit": 1, "seconds": 350, "tail": "boom"}])
        self.assertFalse(run.ok)
        self.assertIn("slow gate: 350 s, above 300 s", run.summary)


class GateStopsTheOldJob(unittest.TestCase):
    def test_the_container_is_stopped_between_the_claim_and_ensure(self):
        # Catches: a killed command's gate job still running in the container beside the new one.
        run = judged(lint_payload())
        stop = f"stop {naming.container_name(run.sq, 'OMI-2', 'gate')}"
        self.assertEqual(run.events[:3], ["claim", stop, "ensure"])
        self.assertEqual(run.events[-2:], [stop, "release"])


class GateBrowser(unittest.TestCase):
    PAGE = "omi-board/tests/e2e/web/page_smoke.browser.mjs"

    def _gate(self, files, browser_files=()):
        # Catches: a web task gated in the base image, where the board-page smoke test cannot load
        # the page, and the smoke test passing by skipping instead of running (OMI-361).
        run = GateRun([REBASED, {**CHANGED, "browser_files": list(browser_files)}, lint_payload()] + [PASSED] * 3,
                      files=files, repo="omi-framework", app="omi-framework/omi-board")
        self.assertTrue(run.ok, run.text)
        return run

    def test_web_file_gets_browser_image_and_step_after_verify(self):
        run = self._gate(["omi-board/scripts/omi_board/web/main.js"], browser_files=[self.PAGE])
        self.assertEqual(len(run.containers.ensured), 1)
        self.assertEqual(run.containers.ensured[0][5], ("browser",))   # extra=
        self.assertEqual(run.commands, ["echo test-app", f"OMI_GATE_BROWSER=1 node --test {self.PAGE}"])
        self.assertEqual(run.logs[1], "/runs/OMI-2/gate-browser-omi--board-tests-e2e-web-page_smoke.log")

    def test_two_browser_files_write_two_logs(self):
        # Catches: two browser files sharing one gate log, so the engineer text points at the wrong output (F-140).
        run = self._gate(["omi-board/scripts/omi_board/web/main.js"],
                         browser_files=[self.PAGE, "omi-board/tests/e2e/web/board_smoke.browser.mjs"])
        self.assertIn("/runs/OMI-2/gate-browser-omi--board-tests-e2e-web-page_smoke.log", run.logs)
        self.assertIn("/runs/OMI-2/gate-browser-omi--board-tests-e2e-web-board_smoke.log", run.logs)

    def test_web_task_without_browser_files_still_gets_browser_image(self):
        # Catches: the image gated on the presence of a browser file, so a task adding web code
        # before its smoke test exists is gated in the base image anyway.
        run = self._gate(["omi-board/scripts/omi_board/web/main.js"])
        self.assertEqual(run.containers.ensured[0][5], ("browser",))

    def test_non_web_task_has_no_browser_extra_or_step(self):
        run = self._gate(["omi-board/scripts/omi_board/items/a.py"], browser_files=[self.PAGE])
        self.assertEqual(run.containers.ensured[0][5], ())
        self.assertEqual(run.commands, ["echo test-app"])

    def test_browser_file_outside_selected_app_is_not_run(self):
        # F-138: only browser files under the selected apps' repo-relative paths run; another app's
        # browser file in the same repo must not run for this task.
        run = self._gate(["omi-board/scripts/omi_board/web/main.js"],
                         browser_files=["omi-squad/tests/e2e/web/other.browser.mjs", self.PAGE,
                                        "tests/e2e/web/root.browser.mjs"])
        self.assertEqual(run.commands[1:], [f"OMI_GATE_BROWSER=1 node --test {self.PAGE}"])


class GateRebasesFirst(unittest.TestCase):
    def test_first_job_call_is_rebase(self):
        # Catches: omi-lint or verify running on the pre-rebase tree, so a check comparing with the
        # current base fails for a task that did nothing wrong.
        self.assertEqual(judged(lint_payload()).jobs.job_calls[0][1:],
                         ("gate_job", ("rebase", "--repo", "/ws/sandbox/api", "--branch", "task/OMI-2",
                                       "--base", "develop")))

    def test_rebase_conflict_returns_not_ok_without_outside_or_stop(self):
        # Catches: a gate rebase conflict reported as a scope stop for main (or stopping other tasks),
        # or going on to omi-lint or verify on a half-rebased tree.
        run = GateRun([{"ok": False, "noop": False, "head_sha": "head", "conflicts": ["a.go"]}])
        self.assertEqual((run.ok, run.outside, run.stop), (False, [], None))
        self.assertIn("- a.go", run.text)
        self.assertIn("task/OMI-2", run.text)
        self.assertEqual(len(run.jobs.job_calls), 1)
        self.assertIn("rebase: FAIL a.go", run.summary)

    def test_gated_sha_is_the_rebase_heads_not_prepare_slots(self):
        # Catches: gated_sha staying the pre-rebase head, so the merge skip-check and later diffs
        # compare against a commit the rebase rewrote.
        run = GateRun([{**REBASED, "noop": False, "head_sha": "rebased-head"}, CHANGED, lint_payload(), PASSED])
        self.assertTrue(run.ok, run.text)
        state = run.state.load("OMI-2")
        self.assertEqual((state["gated_sha"], state["gated_patch_id"]), ("rebased-head", "patch"))

    def test_failed_verify_goes_to_the_engineer_and_gates_nothing(self):
        # Catches: a failing suite passing, or leaving a gated_sha the merge would trust.
        run = GateRun([REBASED, CHANGED, lint_payload(), {"ok": False, "exit": 1, "seconds": 0, "tail": "boom"}])
        self.assertEqual((run.ok, run.outside, run.stop), (False, [], None))
        self.assertIn("`echo test-app` exited 1", run.text)
        self.assertIsNone(run.state.load("OMI-2")["gated_sha"])


if __name__ == "__main__":
    unittest.main()
