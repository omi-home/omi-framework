"""A low-risk task through the whole pipeline on the fake Docker: merge, gate fails, scope, manual gate, fix."""
import dataclasses
import json
import re
import sys
from pathlib import Path
from unittest import mock

from fake_ports import lint_payload, violation
from fake_squad import PipelineBase
from helpers import HUB_LOG, commit, git, run_cli
from omi_squad.entry import wiring
from omi_squad.entry.cli import output, task_commands
from omi_squad.pipeline.domain.stops import Stop, needs_main
from omi_squad.pipeline.use_cases import merge
from omi_squad.pipeline.use_cases import run as run_use
from omi_squad.pipeline.use_cases.run import run
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases import dispatch as agents_dispatch_mod
from omi_squad.agents.use_cases.dispatch import resume as agents_resume
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.paths import hub_path
from omi_squad.shared.domain import naming as docker_naming
from omi_squad.shared.domain.errors import InfraError


class LowRisk(PipelineBase):
    def test_low_risk_task_merges(self):
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        item = self.board.show("OMI-2")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))
        self.assertEqual(self.board.call("locks"), [])
        self.assertEqual(self.board.queue("list"), [])
        self.assertNotIn("task/OMI-2", git(self.fake.hub(), "branch"))
        runs_dir = self.fake.runs("OMI-2")
        self.assertEqual(sorted(p.name for p in runs_dir.iterdir()), ["report.md", "state.json", "summary.md"])
        self.assertIn("verify ran", (runs_dir / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(self.fake.stop_alls, [1])        # idle: every container stopped
        self.assertEqual(git(self.fake.host, "rev-parse", "develop"), git(self.fake.hub(), "rev-parse", "develop"))
        transcript_rm = [argv for argv in self.fake.docker.named("run") if "s-1.jsonl" in " ".join(argv)]
        self.assertTrue(transcript_rm)
        self.assertEqual(self.fake.harness_argvs("reviewer"), [])   # low risk: no reviewer

    def test_merge_records_before_sha(self):
        # Catches (fix-2 #1): develop's sha before the ff read by exec'ing the already-stopped gate
        # container, so before_sha was always None and quality kept the sha^..sha fallback.
        before = git(self.fake.hub(), "rev-parse", "develop")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        result = RunState(self.sq).load("OMI-2")["merge_result"]
        self.assertEqual(result["kind"], "merged")
        self.assertEqual(len(result.get("before_sha", "")), 40)
        self.assertEqual(result["before_sha"], before)
        # The read must not go through the stopped gate container's exec_ (the fake docker runs git
        # regardless of stopped state, so assert the call never happened on that container).
        gate = docker_naming.container_name(self.sq, "OMI-2", "gate")
        self.assertFalse(any(slot == gate and argv[:3] == ["git", "-C", f"/hub/{hub_path(self.sq, 'sandbox/api').name}"]
                             for slot, argv in self.fake.calls))

    def test_merge_without_before_sha_still_merges(self):
        # Catches (fix-1 #1): a failed hub rev-parse raising out of merge_one instead of falling back to
        # before_sha=None (quality then uses its sha^..sha fallback, as before the Git adapter).
        from omi_squad.shared.adapters.git import Git as RealGit

        real_run, sq = RealGit.run, self.sq

        def git_run(_git, repo, *args, check=True):
            if args[:2] == ("rev-parse", f"refs/heads/{sq.base_branch}"):
                return real_run(_git, "/nonexistent", *args, check=check)
            return real_run(_git, repo, *args, check=check)

        with mock.patch.object(RealGit, "run", git_run):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        result = RunState(self.sq).load("OMI-2")["merge_result"]
        self.assertEqual(result["kind"], "merged")
        self.assertNotIn("before_sha", result)

    def test_host_follows_each_merge_while_another_run_is_active(self):
        # Catches: the host's develop lagging every merge while runs overlap, because `finish` syncs it only
        # when nothing is active (the local repo ended two merges behind the hub on 2026-12-11).
        self.board.move_stage("OMI-3", "running")   # another run (its own process) is still going
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "running")   # B untouched, still active
        self.assertEqual(self.fake.stop_alls, [])       # the idle step did not run: the merge itself synced
        self.assertEqual(git(self.fake.host, "rev-parse", "develop"), git(self.fake.hub(), "rev-parse", "develop"))
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))

    def test_dirty_host_gets_a_sync_stop_and_the_merge_stands(self):
        # Catches: a per-merge sync refused by a dirty host being lost (no sync stop for main) while another
        # run is active, or the refusal undoing a merge that already landed on the hub.
        (self.fake.host / "a.go").write_text("package b // dirty\n", encoding="utf-8")
        self.board.move_stage("OMI-3", "running")   # another run, so `finish`'s idle sync does not run either
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged"), ("sandbox/api", "sync")])
        self.assertIn("uncommitted changes", stops[1].detail)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))   # the merge stands
        self.assertEqual((self.board.show("OMI-2")["status"], self.board.show("OMI-2")["stage"]), ("done", "done"))
        self.assertEqual(RunState(self.sq).load("OMI-2")["merge_result"]["kind"], "merged")
        self.assertNotEqual(git(self.fake.host, "rev-parse", "develop"), git(self.fake.hub(), "rev-parse", "develop"))

    def test_dirty_host_alone_gets_one_sync_stop(self):
        # Catches: with nothing else active, the idle `hub.sync` loop adding a second `sync` stop for the same
        # repo and error on top of the per-merge one.
        (self.fake.host / "a.go").write_text("package b // dirty\n", encoding="utf-8")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged"), ("sandbox/api", "sync")])
        self.assertIn("uncommitted changes", stops[1].detail)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))   # the merge stands

    def test_gate_fail_resends_then_passes(self):
        self.fake.verify_plan.write_text("1")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        engineer = self.fake.harness_argvs()
        self.assertEqual(len(engineer), 2)
        self.assertIn("--resume", engineer[1])
        message = [a for a in engineer[1] if "gate-fail-1.md" in a]
        self.assertTrue(message)
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)

    def test_scope_stop_then_gate_after_files_extended_merges(self):
        # Catches: a change outside Files costing the engineer a round (or being told to undo a needed file),
        # instead of stopping for main with attempts unchanged; and `gate` not continuing after Files grow.
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n", "extra.go": "package a\n"},
                                                  rulings=["Ruling: needed extra.go — the reviewer asked for it — none",
                                                            "Ruling: unrelated to the task — none"])
        self.fake.verify_plan.write_text("0")
        self.fake.lint_plan = [lint_payload(violation("scope", "extra.go"))]
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "scope")])
        self.assertIn("extra.go", stops[0].detail)
        self.assertIn("engineer's reason:", stops[0].detail)
        self.assertIn("needed extra.go", stops[0].detail)
        self.assertNotIn("unrelated to the task", stops[0].detail)
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)   # no round spent
        self.assertEqual(len(self.fake.harness_argvs()), 1)                       # no fix round ran
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        self.assertTrue(needs_main(stops[0]))
        # Main extends the task's Files in the plan, approves and re-imports, then `gate` continues to merge.
        plan = self.sq.root / "docs" / "plans" / "p.md"
        text = plan.read_text(encoding="utf-8")
        self.fake.push_to_develop({"extra.go": "package a\n"})   # so the new Modify path exists on develop
        git(self.fake.host, "pull", "-q", "--ff-only", str(self.fake.hub()), "develop")
        plan.write_text(text.replace("- Modify: `a.go`", "- Modify: `a.go`\n- Modify: `extra.go`", 1), encoding="utf-8")
        self.board.call("doc", "approve", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.assertIn("extra.go", [f["path"] for f in self.board.show("OMI-2")["files"]])
        # On the second gate pass the fix history still shows the parked item (waiting); gate must continue.
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)
        self.assertEqual(len(self.fake.harness_argvs()), 1)

    def test_manual_gate_failure_goes_to_the_engineer(self):
        # Catches: a manual `gate` FAIL printing for main and leaving `last_stop` at scope, instead of
        # the engineer getting the gate log in a counted fix round and then merging (OMI-304).
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n", "extra.go": "package a\n"})
        self.fake.verify_plan.write_text("0")
        self.fake.lint_plan = [lint_payload(violation("scope", "extra.go"))]
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "scope")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["last_stop"], "scope")
        # Main extends Files, but the manual gate still fails once on the verify command.
        plan = self.sq.root / "docs" / "plans" / "p.md"
        text = plan.read_text(encoding="utf-8")
        self.fake.push_to_develop({"extra.go": "package a\n"})
        git(self.fake.host, "pull", "-q", "--ff-only", str(self.fake.hub()), "develop")
        plan.write_text(text.replace("- Modify: `a.go`", "- Modify: `a.go`\n- Modify: `extra.go`", 1), encoding="utf-8")
        self.board.call("doc", "approve", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.fake.verify_plan.write_text("1")
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n", "extra.go": "package a // fixed\n"})
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)   # the gate-fail round counts
        argv = self.fake.harness_argvs()
        self.assertEqual(len(argv), 2)   # dispatch + the fix resume, no second dispatch
        self.assertIn("--resume", argv[1])
        self.assertTrue(any("gate-fail-1.md" in a for a in argv[1]), argv[1])
        self.assertNotEqual(RunState(self.sq).load("OMI-2")["last_stop"], "scope")

    def _parked_infra(self, stage):
        """OMI-2 gated with its change pushed, then parked at `waiting` for an infra stop taken at `stage`:
        `gate` passing must go on to review/merge unless the stage was `running` (half-done work)."""
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // done\n"})
        from omi_squad.agents.use_cases.dispatch import dispatch
        from omi_squad.pipeline.use_cases.gate import gate as gate_use
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None)
        ok, text, _, _ = gate_use(self.ports(), self.sq, "OMI-2")
        self.assertTrue(ok, text)
        self.board.move_stage("OMI-2", "waiting")
        state = RunState(self.sq).load("OMI-2")
        state["stage_before_wait"] = stage
        state["last_stop"] = "infra"
        RunState(self.sq).save("OMI-2", state)
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")

    def test_gate_on_a_task_parked_infra_from_merging_goes_on_to_merge(self):
        # Catches: `gate` on a task parked from merging only re-gating and stopping, so main's resume
        # command (`gate`) after an infra stop never merges it.
        self._parked_infra("merging")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")

    def test_gate_on_a_task_parked_infra_from_fixing_without_a_fix_file_goes_on(self):
        # Catches: a task parked from fixing (no fix message to resume with) stranded at `gate` printing
        # ok, so `gate` never reviews or merges it. Recovered first (its work pushed), then gated.
        self._parked_infra("fixing")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")

    def test_gate_rescues_a_fixing_infra_task_whose_last_push_failed(self):
        # Catches: `gate` on a task parked from fixing by an infra stop at the push gating the branch
        # the hub already has, so the finished fix (only in the slot) never merges (fix-2).
        from omi_squad.shared.adapters.docker.containers import DockerContainers
        agents = [self.fake.agent_writes({"a.go": "package a // half-done\n"}, status=None),
                  self.fake.agent_writes({"a.go": "package a // finished\n"})]
        seen = []

        def agent(slot, argv, cwd):
            seen.append(argv)
            return (agents.pop(0) if len(agents) > 1 else agents[0])(slot, argv, cwd)
        self.fake.agent = agent
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            if len(seen) >= 2 and any(a.endswith("slot_job.py") for a in argv) and "finish" in argv:
                raise InfraError("docker push failed")
            return fake_exec(_c, slot, argv, **kwargs)
        with mock.patch.object(DockerContainers, "exec_", exec_):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")], stops)
        self.assertTrue(stops[0].detail.endswith("resume with `omi_squad.py gate OMI-2`"), stops[0].detail)
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["last_stop"], state["stage_before_wait"]), ("infra", "fixing"))
        self.assertEqual(git(self.fake.hub(), "show", "task/OMI-2:a.go"), "package a // half-done")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(git(self.fake.hub(), "show", "develop:a.go"), "package a // finished")
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")

    def test_gate_on_a_blocked_task_parked_infra_from_fixing_does_not_go_on(self):
        # Catches: `gate` recovering/merging a blocked item parked for infra from fixing, overriding
        # main's open question (a blocked item never goes on by itself).
        self._parked_infra("fixing")
        self.board.move_status("OMI-2", "blocked")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual((self.board.show("OMI-2")["stage"], self.board.show("OMI-2")["status"]),
                         ("waiting", "blocked"))

    def test_gate_on_a_blocked_task_parked_infra_from_merging_does_not_go_on(self):
        # Catches: `gate` merging a blocked item parked for infra from merging, overriding main's
        # open question (fix-3: the status guard at task_commands L154).
        self._parked_infra("merging")
        self.board.move_status("OMI-2", "blocked")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual((self.board.show("OMI-2")["stage"], self.board.show("OMI-2")["status"]),
                         ("waiting", "blocked"))

    def test_gate_on_a_task_parked_stalled_from_fixing_does_not_go_on(self):
        # Catches: `gate` recovering a task parked from fixing whose last stop was not infra (a stalled
        # round is resumed with `fix`, never recovered by a gate) (fix-3: the last-stop guard at L131).
        self._parked_infra("fixing")
        state = RunState(self.sq).load("OMI-2")
        state["last_stop"] = "stalled"
        RunState(self.sq).save("OMI-2", state)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")

    def test_gate_on_a_task_parked_conflict_from_merging_does_not_go_on(self):
        # Catches: `gate` merging a task parked from merging whose last stop was conflict (a hand-queued
        # task's merge stopped for main, not an infra stop `gate` continues): the limit
        # last_stop == "infra" after the gate in `_gate_locked` keeps it waiting.
        self._parked_infra("merging")
        state = RunState(self.sq).load("OMI-2")
        state["last_stop"] = "conflict"
        RunState(self.sq).save("OMI-2", state)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")

    def test_infra_stop_at_a_gate_fail_round_names_that_round_and_resuming_it_merges(self):
        # Catches: an infra stop at the gate-fail round naming `fix` with an older message than the gate
        # failure (or none), so the engineer never sees the failure and main cannot resume the round.
        from omi_squad.shared.adapters.docker.containers import DockerContainers
        self.fake.verify_plan.write_text("1")          # the gate fails once
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("main answers the task\n", encoding="utf-8")
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            joined = " ".join(argv)
            if "gate-fail-1.md" in joined:
                raise InfraError("docker down")
            return fake_exec(_c, slot, argv, **kwargs)

        with mock.patch.object(DockerContainers, "exec_", exec_):
            stops = run(self.ports(), self.sq, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")], stops)
        self.assertIn("gate-fail-1.md", stops[0].detail, stops[0].detail)
        self.assertEqual(RunState(self.sq).load("OMI-2")["round_file"], "gate-fail-1.md")
        # Running the command the stop names sends the engineer the gate failure.
        path = re.search(r"`([^`]+)`", stops[0].detail).group(1).split()[-1]
        self.assertTrue(path.endswith("gate-fail-1.md"), path)
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // fixed\n"})
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", path)
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(git(self.fake.hub(), "show", "develop:a.go"), "package a // fixed")
        self.assertIn("gate-fail-1.md", " ".join(self.fake.harness_argvs()[-1]))

    def test_gate_on_a_task_parked_infra_from_running_does_not_go_to_review(self):
        # Catches: `infra` added wholesale to the gate's go-on stops, sending half-done running work to
        # review instead of resuming it with `run`.
        self._parked_infra("running")
        calls = len(self.fake.harness_argvs())
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        self.assertEqual(len(self.fake.harness_argvs()), calls)   # no reviewer, no engineer resume
        self.assertNotEqual(self.board.show("OMI-2")["stage"], "done")

    def test_manual_gate_failure_on_todo_item_does_not_run_the_engineer(self):
        # Catches: a failed `gate` on a never-dispatched `todo` item resuming an engineer (or freeing
        # it back to ready) instead of printing FAIL and restoring the item, as before.
        self._infra_at_gate()
        self.board.move_stage("OMI-2", "ready")   # the board maps stage ready back to status todo
        before = self.board.show("OMI-2")
        self.assertEqual((before["stage"], before["status"]), ("ready", "todo"))
        self.fake.verify_plan.write_text("1")
        calls = len(self.fake.harness_argvs())
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 10, err)
        self.assertTrue(out.startswith("OMI-2 gate FAIL"), out)
        self.assertEqual(len(self.fake.harness_argvs()), calls)
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), (before["stage"], before["status"]))
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))

    def test_scope_stop_without_reason_says_none(self):
        # Catches: a scope stop with no engineer ruling claiming a reason it never gave.
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n", "extra.go": "package a\n"})
        self.fake.lint_plan = [lint_payload(violation("scope", "extra.go"))]
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "scope")])
        self.assertIn("extra.go; engineer's reason: none", stops[0].detail)
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)
        self.assertEqual(len(self.fake.harness_argvs()), 1)

    def _killed_run(self):
        """OMI-2 as a killed `run` left it: stage `running`, a DONE report, its commit only on the work volume.
        Returns the engineer container's name."""
        ports = wiring.agents_ports(self.sq, self.board)
        self.board.lock("OMI-2")
        self.board.move_stage("OMI-2", "running")
        name = ports.containers.ensure("OMI-2", "engineer-x", home="eng", work=True)
        ports.jobs.prepare_slot(name, "sandbox/api", "OMI-2")
        run_id = self.board.agent_run_start("OMI-2", slot="engineer", account="A", profile="engineer",
                                            harness="claudecode", model="sonnet", effort="medium")
        ports.files.write("OMI-2", "running.json", json.dumps({
            "profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium", "account": "A",
            "run_id": run_id, "slot": "engineer", "role": "engineer"}))
        commit(self.fake.slot_dir(name) / "sandbox" / "api", {"a.go": "package a // killed\n"}, "feat: OMI-2")
        ports.files.write("OMI-2", "report.md", "Status: DONE\nRulings: none\n")
        return name

    def _gate_merges_killed_run(self):
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(git(self.fake.hub(), "show", "develop:a.go"), "package a // killed")
        self.assertEqual(self.fake.harness_argvs(), [])   # the finished run is not repeated
        rows = [r for r in self.board.call("agent-run", "list")["runs"] if r["key"] == "OMI-2"]
        self.assertEqual([r["outcome"] for r in rows], ["error"])

    def test_gate_merges_the_unpushed_work_of_a_killed_run(self):
        # Catches: commits made after the host command was killed never reaching the hub (OMI-494).
        self._killed_run()
        self._gate_merges_killed_run()

    def test_gate_merges_killed_work_whose_container_is_gone(self):
        # Catches: an image rebuild removing the container before the rescue, and the volume's commits with it.
        self.fake.docker(["docker", "rm", "-f", self._killed_run()])
        self._gate_merges_killed_run()

    def test_run_merges_the_unpushed_work_of_a_killed_run(self):
        # Catches: `run` dispatching over an item left at `running`, so its unpushed commit is lost.
        self._killed_run()
        self._run_merges_killed_work()

    def test_run_merges_the_unpushed_work_of_a_killed_fix_round(self):
        self._killed_run()
        self.board.move_stage("OMI-2", "fixing")
        self._run_merges_killed_work()

    def _run_merges_killed_work(self):
        code, out, err = run_cli(self.sq.root, "run", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(git(self.fake.hub(), "show", "develop:a.go"), "package a // killed")
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.fake.harness_argvs(), [])

    def test_run_of_an_item_killed_before_its_engineer_started_merges(self):
        # Catches: `run` stuck on an item left at `running` with no container, no run file and no session.
        self.board.lock("OMI-2")
        self.board.move_stage("OMI-2", "running")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertEqual(len(self.fake.harness_argvs()), 1)

    def test_manual_gate_after_infra_continues_to_merge(self):
        # Catches: a passing `gate` leaving the item in stage gate, which no command resumes (OMI-8).
        self._infra_at_gate()
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(len(self.fake.harness_argvs()), 1)   # no second dispatch

    def test_manual_gate_holds_the_live_lock_only_while_it_gates(self):
        # Catches: a second command starting on the item during the manual gate, or the `run` it goes on through
        # refused by the lock `gate` still holds.
        self._infra_at_gate()
        locks, seen, real_gate = self.ports().merge_lock, [], task_commands.gate

        def gate(p, sq, key):
            seen.append(locks.held(f"live-{key}"))
            return real_gate(p, sq, key)

        with mock.patch.object(task_commands, "gate", gate):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, seen), (0, [True]), err + out)
        self.assertFalse(locks.held("live-OMI-2"))

    def test_manual_gate_that_raises_frees_the_live_lock(self):
        self._infra_at_gate()
        with mock.patch.object(task_commands, "gate", side_effect=InfraError("slot gone")):
            code, _, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 3, err)
        self.assertFalse(self.ports().merge_lock.held("live-OMI-2"))

    def test_manual_gate_on_blocked_item_does_not_merge(self):
        # Catches: `gate` merging an item that waits for main's answer.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))

    def test_manual_gate_brings_slots_up_first(self):
        # Catches: `gate` failing after a run stopped the slots.
        self._infra_at_gate()
        seen, real_gate = [], task_commands.gate

        def gate(p, sq, key):
            seen.append(len(self.fake.ups))
            return real_gate(p, sq, key)

        before = len(self.fake.ups)
        with mock.patch.object(task_commands, "gate", gate):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, seen[0]), (0, before + 1), err)

    def test_fix_builds_the_image_before_the_lock(self):
        # Catches: an image build between `fix`'s two locks, where another command takes the item.
        answer = self.sq.root / "answer.md"
        answer.write_text("do it\n", encoding="utf-8")
        locks, seen = self.ports().merge_lock, []

        def ensure(sq, *args):
            seen.append(locks.held("live-OMI-2"))
            raise InfraError("build failed")

        with mock.patch.object(task_commands.docker_images, "ensure_image", ensure):
            code, _, err = run_cli(self.sq.root, "fix", "OMI-2", str(answer))
        self.assertEqual((code, err.strip(), seen), (3, "omi-squad: build failed", [False]))
        self.assertEqual(list(self.fake.runs("OMI-2").glob("fix-*.md")), [])   # nothing for a reviewer to read
        self.assertFalse(locks.held("live-OMI-2"))

    def test_manual_gate_fail_ends_with_the_idle_step(self):
        # Catches: `gate` skipping run/merge's idle step, so slots it started are never stopped.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")   # a blocked item's FAIL is printed, not sent to the engineer
        self.fake.verify_plan.write_text("1")
        seen = []
        with mock.patch.object(run_use, "finish", lambda p, sq, result: seen.append(result) or result):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, seen), (10, [[]]), err)

    def test_gate_json_stops_have_no_sync_key(self):
        # Catches: `gate --json` building stop dicts with vars(s), so a Stop's riding `sync` field leaks a
        # `"sync": null` key (or a nested Stop that cannot serialize) into the JSON output.
        import json
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        # A dead-drainer row at merging, so `gate`'s idle drain produces one stop to check
        # the keys of (its rebase conflicts, via the mocked merge_one below).
        self._queued_at_merging("OMI-3")

        def conflict(p, sq, key):
            if key == "OMI-3":
                p.board.move_stage(key, "merging")
                p.board.queue("done", key)
                merge._set_result(p, key, "conflict", "rebase conflicts")
                return Stop(key, "conflict", "rebase conflicts")
            return Stop(key, "merged", "deadbeef")

        with mock.patch.object(merge, "merge_one", conflict):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2", "--json")
        self.assertEqual(code, 10, err + out)
        data = json.loads(out)
        self.assertEqual(set(data), {"key", "ok", "detail", "stops"})
        self.assertEqual(len(data["stops"]), 1)
        self.assertEqual(set(data["stops"][0]), {"key", "kind", "detail"})
        self.assertEqual(data["stops"][0]["key"], "OMI-3")
        self.assertEqual(data["stops"][0]["kind"], "conflict")

    def test_manual_gate_keeps_a_blocked_item_blocked(self):
        # Catches: a manual gate on a blocked item clearing `blocked`, so main's open question is lost.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("waiting", "blocked"))

    def test_manual_gate_infra_error_restores_the_item(self):
        # Catches: an InfraError in a manual gate leaving a blocked item moved off `blocked`.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")

        def broken(p, sq, key):
            p.board.move_stage(key, "review")
            p.board.move_status(key, "todo")
            raise InfraError("slot gone")

        with mock.patch.object(task_commands, "gate", broken):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 3, err)
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("waiting", "blocked"))

    def test_manual_gate_fail_with_nothing_active_stops_slots(self):
        # Catches: `gate` leaving the slots it started running when no task is active.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        self.fake.verify_plan.write_text("1")
        stops = len(self.fake.stop_alls)   # the parked infra stop already stopped them once
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 10, err)
        self.assertEqual(self.fake.stop_alls[stops:], [1])   # idle again: stopped, the group kept

    def test_gate_on_queued_item_refuses_without_starting_a_container(self):
        # Catches: `gate` spending a gate and a review on an item the merge queue already owns.
        self._queued_at_merging("OMI-2")
        ups_before, calls_before = len(self.fake.ups), list(self.fake.calls)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 1, err + out)
        self.assertIn("OMI-2 is in the merge queue: run merge", err + out)
        self.assertEqual(len(self.fake.ups), ups_before)
        self.assertEqual(self.fake.calls, calls_before)
        self.assertEqual(self.fake.harness_argvs(), [])

    def test_manual_gate_fail_still_reports(self):
        # Catches: a blocked item's manual gate FAIL going to the engineer (who was never asked) or
        # vanishing, instead of being printed for main after the idle step.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        self.fake.verify_plan.write_text("1")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 10, err)
        self.assertTrue(out.startswith("OMI-2 gate FAIL"), out)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))

    def test_cli_gate_prints_stop_lines_as_they_happen(self):
        # Catches: `gate` recovery holding its stop lines until the end, unlike `run` and `fix`.
        self._infra_at_gate()
        printed = []
        real = output._print_stop
        with mock.patch.object(output, "_print_stop", lambda stop: printed.append(stop.key) or real(stop)):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, printed), (0, ["OMI-2"]), err)
        self.assertEqual(out.strip(), f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}")

    def test_needs_decision_stops(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="which table?")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual([(s.kind, s.detail) for s in stops], [("needs_decision", "which table?")])
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))
        self.assertEqual(self.fake.stop_alls, [1])          # idle: stopped (the waiting task keeps its group)

    def test_gate_after_needs_decision_goes_on_to_review_and_merge(self):
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // decision\n"},
                                                  status="NEEDS_DECISION", question="which table?")
        stops = run(self.ports(), self.sq, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "needs_decision")])
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)

    def test_gate_after_blocked_stop_goes_on_to_review_and_merge(self):
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // blocked\n"},
                                                  status="BLOCKED", question="blocked by dependency")
        stops = run(self.ports(), self.sq, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "blocked")])
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_gate_after_cancelled_stop_does_not_merge(self):
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // cancelled\n"},
                                                  status="NEEDS_DECISION", question="which table?")
        run(self.ports(), self.sq, ["OMI-3"])
        self.board.move_stage("OMI-3", "ready")
        self.board.call("move", "OMI-3", "--status", "cancelled", "--reason", "cancelled by test")
        with mock.patch.object(task_commands, "gate", return_value=(True, "", [], None)):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, "OMI-3 gate ok"), err)
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))

    def test_fix_after_decision_does_not_count(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="which table?")
        run(self.ports(), self.sq, ["OMI-2"])
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("use orders\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "y\n"})
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)   # an answer is not a failed round

    def test_stalled_dispatch_parks_and_fix_resumes(self):
        # Catches: a hung run stopping somewhere other than `waiting`, or a stalled fix round not counting.
        detail = "engineer run passed 60 min with no result; see /runs/OMI-2"
        with mock.patch.object(agents_dispatch_mod, "dispatch", mock.Mock(return_value=Outcome("stalled", detail))):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual([(s.key, s.kind, s.detail) for s in stops], [("OMI-2", "stalled", detail)])
        from omi_squad.entry.cli.output import _stop_line
        self.assertTrue(_stop_line(stops[0]).startswith("OMI-2 stalled: "), _stop_line(stops[0]))
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        self.assertEqual(RunState(self.sq).load("OMI-2")["last_stop"], "stalled")
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("run the tests in the foreground\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "y\n"})
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)   # a stalled fix round counts
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")

    def test_first_gate_sees_develop_commit_that_landed_while_it_ran(self):
        # Catches: the first gate comparing the pre-rebase tree with the current base, failing a
        # verify that needs develop's new file and costing the engineer a round for nothing.
        landed = self.fake.tmp / "landed.txt"

        def elsewhere(key, cwd):
            if not landed.exists():
                landed.parent.mkdir(parents=True, exist_ok=True)
                landed.write_text("1", encoding="utf-8")
                self.fake.push_to_develop({"other.go": "package a // elsewhere\n"})

        check = self.fake.tmp / "check_landed.py"
        check.write_text("import pathlib, sys\n"
                         "sys.exit(0 if pathlib.Path('other.go').exists() else 1)\n", encoding="utf-8")
        cmd = f'"{sys.executable}" "{check.as_posix()}"'
        sq = dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], verify=[cmd])])
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"}, also=elsewhere)
        stops = run(wiring.pipeline_ports(sq, self.board), sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)   # no round spent
        self.assertIn("other.go", git(self.fake.hub(), "ls-tree", "-r", "--name-only", "develop"))

    def test_conflict_goes_back_to_engineer(self):
        # The first run's change to a.go meets another a.go change that lands on develop meanwhile.
        def elsewhere(key, cwd):
            if not (self.fake.tmp / "pushed").exists():
                (self.fake.tmp / "pushed").write_text("1")
                self.fake.push_to_develop({"a.go": "package a // elsewhere\n"})

        def resolve(key, cwd):
            git(cwd, "fetch", "-q", "origin")
            git(cwd, "reset", "-q", "--hard", "origin/develop")
            (cwd / "a.go").write_text("package a // both\n", encoding="utf-8")

        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"}, also=elsewhere)
        real_resume = agents_resume
        seen = {}

        def resume(ports, sq, key, message_file, role="engineer", profile=None, prefer=None):
            seen["text"] = (self.fake.runs(key) / Path(message_file).name).read_text(encoding="utf-8")
            self.fake.agent = self.fake.agent_writes({}, also=resolve)
            return real_resume(ports, sq, key, message_file, role, profile, prefer=prefer)

        with mock.patch.object(agents_dispatch_mod, "resume", resume):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertIn("a.go", seen["text"])
        self.assertIn("feat: elsewhere", seen["text"])
        self.assertEqual(git(self.fake.hub(), "show", "develop:a.go"), "package a // both")
        self.assertEqual(git(self.fake.hub(), "log", "--merges", "--oneline", "develop"), "")


if __name__ == "__main__":
    unittest.main()
