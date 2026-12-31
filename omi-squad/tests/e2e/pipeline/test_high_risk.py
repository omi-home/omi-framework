"""A high-risk task: review findings, fix rounds and re-reviews."""
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

from fake_ports import lint_payload
from fake_squad import PipelineBase, result_json
from helpers import HUB_LOG, git, run_cli
from omi_squad.entry import wiring
from omi_squad.pipeline.domain.stops import waits_for_main
from omi_squad.pipeline.use_cases.run import run
from omi_squad.pipeline.use_cases.review import review
from omi_squad.agents.use_cases import dispatch as agents_dispatch_mod
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.adapters.docker.containers import DockerContainers


class HighRisk(PipelineBase):
    def test_high_risk_findings_stop_then_fix(self):
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error", "No findings.")
        stops = run(self.ports(), self.sq, ["OMI-3"])
        self.assertEqual([(s.kind, s.detail) for s in stops], [("findings", "runs/OMI-3/review.md")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        request = (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")
        self.assertIn("git diff origin/develop...HEAD", request)
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        # Catches: a still-open previous finding hidden in the Previous findings section, so it merges unseen.
        self.assertIn("repeat each still-open one as a finding line outside it", requests[0])
        self.assertIn('`## Previous findings` section after the findings, just before the last line `Verdict: ...`',
                      requests[0])
        reviews = self.fake.harness_argvs("reviewer")
        self.assertEqual(len(reviews), 2)
        self.assertIn("--resume", reviews[1])
        self.assertEqual(RunState(self.sq).load("OMI-3")["attempts"], 1)   # review fixes count

    def test_both_requests_name_what_omi_lint_checked(self):
        # Catches: a reviewer looking again for what omi-lint found clean, or a re-review told the first gate's groups.
        layout, scope = ({"group": "layout", "checks": "names"}, {"group": "scope", "checks": "outside files"})
        self.fake.lint_plan = [lint_payload(clean=[layout], off=["architecture", "linters"]), lint_payload(clean=[scope])]
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        run(self.ports(), self.sq, ["OMI-3"])
        folder = self.fake.runs("OMI-3")
        ran = "omi-lint ran these rules on this diff without a violation; do not look for them again:\n"
        proof = "\nEngineer's proof that tests fail without the code"
        self.assertIn(f"{ran}- layout: names\nThese groups are off, so they are yours to check:\n- architecture\n"
                      f"omi-lint ran no linter (the settings name none for the changed apps); "
                      f"a linter inside a test command shows in the gate logs.\n{proof}",
                      (folder / "review-request.md").read_text(encoding="utf-8"))
        (folder / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        requests, write = {}, self.fake.reviewer_writes("No findings.")

        def reviewer(slot, argv, cwd):   # a merge clears the run folder, so read the requests here
            requests.update((name, (folder / name).read_text(encoding="utf-8"))
                            for name in ("review-request.md", "review-request-full.md"))
            return write(slot, argv, cwd)
        self.fake.reviewer = reviewer
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertEqual(len(requests), 2)
        for name, request in requests.items():
            with self.subTest(name):
                self.assertIn(f"{ran}- scope: outside files\n{proof}", request)
                self.assertNotIn("- layout: names", request)

    def _cover(self, report):
        """The app's verify becomes one that writes `report` (None: nothing) as its coverage file."""
        script = self.fake.tmp / "cover.py"
        script.write_text("" if report is None else
                          f"open('c.out', 'w').write({report!r})\n", encoding="utf-8")
        command = f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}"'
        self.sq.apps[0]["verify"] = [{"run": command, "coverage": "c.out"}]

    def _request_and_summary(self):
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        seen, write = {}, self.fake.reviewer_writes("No findings.")

        def reviewer(slot, argv, cwd):   # a merge clears the run folder, so read the files here
            seen.update((name, (self.fake.runs("OMI-3") / name).read_text(encoding="utf-8"))
                        for name in ("review-request.md", "summary.md"))
            return write(slot, argv, cwd)
        self.fake.reviewer = reviewer
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "merged")])
        return seen["review-request.md"], seen["summary.md"]

    def test_review_request_holds_the_untested_places(self):
        # Catches: the real omi-lint command and the gate job not fitting together.
        self._cover("mode: set\nshared.go:1.1,1.20 1 0\n")
        request, summary = self._request_and_summary()
        self.assertIn("Added lines no test the gate ran covers (a report, not a refusal; a missing test for a "
                      "branch that matters is a `risk`):\n- shared.go: no test runs line 1\n\nEngineer's proof", request)
        self.assertIn("shared.go:1: [untested-lines] no test runs line 1", summary)

    def test_missing_coverage_file_is_named_and_the_gate_passes(self):
        self._cover(None)
        request, summary = self._request_and_summary()
        self.assertIn("untested-lines: not checked for sandbox/api: omi-lint: cannot read coverage", summary)
        self.assertNotIn("Added lines no test the gate ran covers", request)

    def test_manual_gate_after_infra_reviews_then_merges(self):
        # Catches: a passing manual gate skipping the review of a high-risk item.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self._infra_at_gate("OMI-3")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))

    def _reviewer_infra(self, session="r-9"):
        """A reviewer run that ends in an error result and writes no review.md (container or API trouble)."""
        self.fake.reviewer = lambda slot, argv, cwd: result_json(session=session, ok=False)

    def test_review_infra_stop_then_manual_gate_reviews_fresh(self):
        # Catches: an infra stop in review saving reviewed_sha, so the next review resumes a dead session on an
        # empty diff, and `gate` refusing to continue an item left at stage review (OMI-67).
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self._reviewer_infra()
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "infra")])
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual((state["reviewed_sha"], state["reviewer_session"]), (None, None))
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        self.assertEqual(RunState(self.sq).load("OMI-3")["stage_before_wait"], "review")
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertIn("git diff origin/develop...HEAD", requests[0])
        self.assertNotIn("--resume", self.fake.harness_argvs("reviewer")[-1])

    def test_re_review_infra_stop_starts_the_next_review_fresh(self):
        # Catches: a failed re-review keeping the earlier reviewed_sha/session, so the next one diffs since it.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "findings")])
        self.assertIsNotNone(RunState(self.sq).load("OMI-3")["reviewed_sha"])
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self._reviewer_infra()
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "infra")])
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual((state["reviewed_sha"], state["reviewer_session"]), (None, None))

    def test_re_review_of_a_lost_session_starts_fresh(self):
        # Catches: a re-review whose reviewer session is gone (volume removed) stopping infra once (F-15).
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "findings")])
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        write = self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: "" if "--resume" in argv else write(slot, argv, cwd)
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            done = fake_exec(_c, slot, argv, **kwargs)
            if argv[0] == "claude" and "--resume" in argv and "/opt/omi/reviewer" in argv:
                done.stderr = "No conversation found with session ID: r-1"
            return done
        with mock.patch.object(DockerContainers, "exec_", exec_):
            stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        reviews = self.fake.harness_argvs("reviewer")
        self.assertIn("--resume", reviews[1])
        self.assertNotIn("--resume", reviews[2])
        self.assertIn("/runs/OMI-3/review-request-full.md", " ".join(reviews[2]))   # it never saw the old diff

    def test_findings_stop_moves_the_item_to_waiting(self):
        # Catches: an item stopped at findings left at stage review, as if a reviewer still ran on it (OMI-83).
        self._findings_stop()
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("review", "findings"))
        self.assertTrue(waits_for_main(self.board.show("OMI-3")))
        self.assertEqual(self.fake.stop_alls, [1])   # stopped, its group and sessions kept

    def test_fix_of_a_waiting_item_goes_fixing_then_review(self):
        self._findings_stop()
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.board.move_stage = mock.Mock(wraps=self.board.move_stage)
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        stages = [c.args[1] for c in self.board.move_stage.call_args_list]
        self.assertEqual(stages[0], "fixing")
        self.assertLess(stages.index("fixing"), stages.index("review"))
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_gate_on_dead_re_review_goes_on_to_review(self):
        # Catches: a re-review that died (squad process stopped) leaving the item at stage review with
        # last_stop still `findings` from the round before, so `gate` passes without ever running a reviewer.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "findings")])
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self._reviewer_infra()
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "infra")])
        # The squad process died mid re-review: no stage move since, stage stays review, last_stop is the
        # stale findings from the round before, and no reviewer is running any more.
        state = RunState(self.sq).load("OMI-3")
        state["last_stop"] = "findings"
        RunState(self.sq).save("OMI-3", state)
        self.board.move_stage("OMI-3", "review")
        self.assertEqual(RunState(self.sq).load("OMI-3")["last_stop"], "findings")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        reviews = len(self.fake.harness_argvs("reviewer"))
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), reviews + 1)   # gate, then a reviewer
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_gate_on_a_findings_item_asks_for_no_empty_review(self):
        # Catches: `gate` on an item stopped at findings re-reviewing reviewed_sha..HEAD with reviewed_sha == HEAD.
        self._findings_stop()
        reviewed = RunState(self.sq).load("OMI-3")["reviewed_sha"]
        fix = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        fix("ignored", ["/runs/OMI-3/task.md", "/opt/omi/engineer"], self.fake.host)
        pushed = subprocess.run(["git", "-C", str(self.fake.host), "push", "-q", "--force",
                                 f"file://{self.fake.hub()}", "HEAD:refs/heads/task/OMI-3"],
                                capture_output=True, text=True)
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, "OMI-3 gate ok"), err)
        self.assertFalse([r for r in requests if f"git diff {reviewed}..HEAD" in r])
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))

    def test_review_of_an_unchanged_head_reviews_the_whole_diff(self):
        # Catches: a re-review resumed on `git diff <sha>..HEAD` when nothing changed since that review.
        self._findings_stop()
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual(state["reviewed_sha"], state["gated_sha"])
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-3"))
        request = (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")
        self.assertIn("git diff origin/develop...HEAD", request)
        self.assertNotIn("--resume", self.fake.harness_argvs("reviewer")[-1])

    def test_fresh_re_review_gets_the_full_diff_on_the_last_reviewer_profile(self):
        # Catches: a re-review that cannot resume running fresh on the since-last-review diff only, on whichever
        # reviewer profile comes first (OMI-77 risk 1).
        self._findings_stop()
        reviewer = agents_dispatch_mod.last_run(wiring.agents_ports(self.sq, self.board), "OMI-3", "reviewer")["profile"]
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        requests, write = {}, self.fake.reviewer_writes("No findings.")

        def review(slot, argv, cwd):
            if "--resume" in argv:
                return ""
            path = next(w for w in " ".join(argv).split() if w.startswith("/runs/OMI-3/review-request"))
            requests["fresh"] = (self.fake.runs("OMI-3") / Path(path.rstrip(".,")).name).read_text(encoding="utf-8")
            return write(slot, argv, cwd)
        self.fake.reviewer = review
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            done = fake_exec(_c, slot, argv, **kwargs)
            if argv[0] == "claude" and "--resume" in argv and "/opt/omi/reviewer" in argv:
                done.stderr = "No conversation found with session ID: r-1"
            return done
        self.board.pick = mock.Mock(wraps=self.board.pick)
        with mock.patch.object(DockerContainers, "exec_", exec_):
            stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertIn("git diff origin/develop...HEAD", requests["fresh"])
        self.assertIn(mock.call(reviewer), self.board.pick.call_args_list)

    def _re_review_requests(self, *fixes):
        """Both request files of a re-review after `fixes` were written to the run folder."""
        self._findings_stop()
        for name in fixes:
            (self.fake.runs("OMI-3") / name).write_text("answer\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-3")
        state["reviewed_sha"] = git(self.fake.hub(), "rev-parse", "develop")   # something changed since
        state["reviewed_patch_id"] = None
        state["reviewed_read_patch_id"] = "patch-before"   # the patch read, changed since: a re-review
        RunState(self.sq).save("OMI-3", state)
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-3"))
        return [(self.fake.runs("OMI-3") / name).read_text(encoding="utf-8")
                for name in ("review-request.md", "review-request-full.md")]

    def test_re_review_names_the_latest_fix_message(self):
        # Catches: a reviewer repeating a question main already answered; fix-10 sorting before fix-2 as text.
        for request in self._re_review_requests("fix-1.md", "fix-2.md", "fix-10.md"):
            self.assertIn("Main's answer to them: /runs/OMI-3/fix-10.md. A question answered there, or a finding "
                          "main rejects there with a reason, is closed: mark it fixed and do not repeat it.", request)
            self.assertNotIn("fix-2.md", request)

    def test_fix_round_without_a_commit_gives_the_fresh_reviewer_mains_answer(self):
        # Catches: main answering or rejecting a finding, the engineer committing nothing, and a fresh reviewer
        # that never heard of either raising the same finding again.
        self._findings_stop()
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("not a defect: the caller checks\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({})
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertNotIn("--resume", self.fake.harness_argvs("reviewer")[-1])
        self.assertIn("git diff origin/develop...HEAD", requests[0])
        self.assertIn("Your previous findings: /runs/OMI-3/review-previous.md.", requests[0])
        self.assertIn("Main's answer to them: /runs/OMI-3/fix-1.md.", requests[0])

    def test_fix_round_without_a_commit_after_develop_moves_gives_mains_answer(self):
        # Catches: a rebase alone (develop moved, engineer committed nothing) making the fix round
        # look like a changed patch, so the fresh reviewer resumes on the since-last-review diff
        # without main's answer and raises the answered finding again.
        self._findings_stop()
        self.fake.push_to_develop({"other.go": "package a // elsewhere\n"})
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("not a defect: the caller checks\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({})
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertNotIn("--resume", self.fake.harness_argvs("reviewer")[-1])
        self.assertIn("git diff origin/develop...HEAD", requests[0])
        self.assertNotIn("changes since your last review", requests[0])
        self.assertIn("Your previous findings: /runs/OMI-3/review-previous.md.", requests[0])
        self.assertIn("Main's answer to them: /runs/OMI-3/fix-1.md.", requests[0])

    def test_review_after_a_re_review_that_ended_infra_names_mains_answer(self):
        # Catches: the infra stop clearing reviewed_sha, so the next fresh reviewer never hears of main's answer.
        self._findings_stop()
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("not a defect: the caller checks\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self._reviewer_infra()
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "infra")])
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual(code, 0, err + out)
        self.assertIn("git diff origin/develop...HEAD", requests[0])
        self.assertIn("Your previous findings: /runs/OMI-3/review-previous.md.", requests[0])
        self.assertIn("Main's answer to them: /runs/OMI-3/fix-1.md.", requests[0])

    def test_re_review_without_a_fix_message_has_no_answer_line(self):
        for request in self._re_review_requests():
            self.assertNotIn("Main's answer", request)

    def test_status_shows_waiting_with_the_stop(self):
        self._findings_stop()
        code, out, err = run_cli(self.sq.root, "status")
        self.assertEqual(code, 0, err)
        self.assertIn("waiting (findings)", next(x for x in out.splitlines() if x.startswith("OMI-3")))

    def _previous(self, key="OMI-3"):
        """The earlier review whose findings a re-review restates (copied to review-previous.md)."""
        self.fake.runs(key).mkdir(parents=True, exist_ok=True)
        (self.fake.runs(key) / "review.md").write_text("runs.py:L104-117: risk: unchecked\n", encoding="utf-8")

    def test_previous_findings_are_not_new(self):
        # Catches: a re-review that lists its old findings as fixed stopping as `findings` forever (OMI-17).
        previous = "## Previous findings\n\n- `runs.py:L104-117: risk: fixed.`\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.\n\nVerdict: Ship.\n\n" + previous)
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "merged")])

    def test_verdict_after_previous_findings_passes(self):
        # The order the request asks for: findings, then Previous findings, then the Verdict line.
        review = "## Previous findings\n\nruns.py:L104-117: risk: fixed.\n\nVerdict: ship"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes(review)
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "merged")])

    def test_bold_label_inside_previous_findings_keeps_the_section(self):
        # Catches: a bold label with text (`**Fixed:** ...`) ending the section, so old findings count as new.
        previous = ("## Previous findings\n\n**Fixed:** runs.py:L104-117\n"
                    "- `runs.py:L104-117: risk: fixed.`\n")
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.\n\nVerdict: Ship.\n\n" + previous)
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "merged")])

    def test_new_finding_before_previous_findings_stops(self):
        previous = "**Previous findings**\n\nruns.py:L104-117: risk: fixed.\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: bug: wrong value\n\n" + previous)
        stops = run(self.ports(), self.sq, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "findings")])

    def test_new_finding_after_previous_findings_section_stops(self):
        # Catches: a Previous findings section placed first hiding the new findings under a later heading.
        review = ("## Previous findings\n\nruns.py:L104-117: risk: fixed.\n\n"
                  "## New findings\n\nshared.go:L1: bug: wrong value\n")
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes(review)
        stops = run(self.ports(), self.sq, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "findings")])

    def test_bold_only_label_inside_previous_findings_keeps_the_section(self):
        # Catches: a bold-only label (`**Fixed:**`) ending the section, so old findings count as new.
        previous = "## Previous findings\n\n**Fixed:**\n\nruns.py:L104-117: risk: fixed.\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.\n\nVerdict: Ship.\n\n" + previous)
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "merged")])

    def test_re_review_range_diff_after_develop_moves_excludes_the_other_task(self):
        # Catches: a re-review diffing <reviewed>..HEAD after a rebase and showing the reviewer
        # another task's commit that landed on develop between the rounds.
        self._findings_stop()
        self.fake.push_to_develop({"other.go": "package a // elsewhere\n"})
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        seen = {}
        write = self.fake.reviewer_writes("No findings.")

        def reviewer(slot, argv, cwd):
            if "--resume" in argv:
                seen["cwd"] = cwd
                seen["request"] = (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")
            return write(slot, argv, cwd)

        self.fake.reviewer = reviewer
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        cmd = re.search(r"git range-diff [^\n`]+", seen["request"]).group(0)
        clone = seen["cwd"]   # the reviewer's clone root (/ws/sandbox/api on the host)
        # Run the request's own command in the reviewer's clone: only this task's commits may show,
        # never the other.go commit that landed on develop meanwhile.
        shown = git(clone, *cmd.split()[1:])
        self.assertIn("= 1:", shown)   # the earlier commit was already read
        self.assertIn("> 2:", shown)   # the fix commit to read with `git show <sha>`
        self.assertNotIn("other.go", shown)
        self.assertNotIn("feat: elsewhere", shown)
        new_sha = re.search(r"> 2:  ([0-9a-f]+)", shown).group(1)
        self.assertIn("shared.go", git(clone, "show", "--stat", new_sha))
        # The merged develop carries both the engineer's first and second change.
        self.assertIn("beta, checked", git(self.fake.hub(), "show", "develop:shared.go"))
        self.assertIn("other.go", git(self.fake.hub(), "ls-tree", "-r", "--name-only", "develop"))

    def test_new_finding_appended_inside_previous_findings_stops(self):
        # Catches: a new finding written after the previous list, with no heading, hidden as a previous one.
        review = "## Previous findings\n\nruns.py:L104-117: risk: fixed.\nshared.go:L1: bug: wrong value\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes(review)
        stops = run(self.ports(), self.sq, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "findings")])


if __name__ == "__main__":
    unittest.main()
