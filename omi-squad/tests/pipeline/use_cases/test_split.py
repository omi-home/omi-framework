"""split: the refusals, what the first sub-task takes over, and the undo of a failed hand-over."""
import dataclasses
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fake_ports import FakeMergeLock, FakeWarnings, pipeline_fake_ports
from omi_squad.pipeline.use_cases.split import split
from omi_squad.shared.adapters.run_files import RunFiles
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError, SquadError

LAST_RUN = {"role": "engineer", "profile": "engineer-deep", "model": "opus"}
MESSAGE = """OMI-5 was split into sub-tasks. You go on with the first one, OMI-7, in the same session.

- Read /runs/OMI-7/task.md: it is your task now. Leave the other parts of OMI-5 alone.
- Your commits are on the branch task/OMI-7. Keep them.
- The report goes to /runs/OMI-7/report.md.
"""


class Board:
    def __init__(self, events):
        self.events, self.error, self.queued = events, None, []
        self.items = {
            "OMI-5": {"key": "OMI-5", "repo": "sandbox/api", "status": "in_progress", "stage": "waiting",
                      "plan_task_number": 5, "sub_tasks": ["OMI-7", "OMI-8"]},
            "OMI-7": {"key": "OMI-7", "repo": "sandbox/api", "status": "todo", "stage": "ready", "sub_tasks": [],
                      "files": [{"action": "modify", "path": "a.py"},
                                {"action": "test", "path": "b.py", "run_only": True}]}}

    def show(self, key):
        return dict(self.items[key])

    def queue(self, action, key=None):
        assert action == "list"
        return [{"key": k} for k in self.queued]

    def call(self, *args, stdin=None):
        self.events.append(" ".join(args))
        if self.error:
            raise self.error


class Hub:
    """The git port on a hub with `branches` (name -> commit), where the item changed `changed`."""

    def __init__(self, events):
        self.events, self.branches, self.changed = events, {"task/OMI-5": "c5"}, ["a.py", "b.py"]

    def run(self, repo, *args, check=True):
        if args[0] == "rev-parse":
            return self.branches.get(args[-1].removeprefix("refs/heads/"), "")
        if args[:2] == ("branch", "-D"):
            del self.branches[args[2]]
        elif args[0] == "branch":
            self.branches[args[1]] = self.branches[args[2]]
        self.events.append("git " + " ".join(args))
        return "\n".join(self.changed) if "diff" in args else ""


class Lock(FakeMergeLock):
    """`on_lock` runs as the first lock is taken: what another command did just before."""
    on_lock = None

    def lock_live(self, name):
        if self.on_lock:
            self.on_lock()
        return super().lock_live(name)


class Split(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.reset()

    def reset(self):
        self.sq = SimpleNamespace(root=Path(tempfile.mkdtemp(dir=self._tmp.name)), base_branch="develop")
        self.events, self.last = [], LAST_RUN
        self.board, self.hub, self.lock = Board(self.events), Hub(self.events), Lock()
        self.state, self.runs, self.warnings = RunState(self.sq), RunFiles(self.sq), FakeWarnings()
        self.cleanup_error = self.design_error = None
        self.state.save("OMI-5", {**self.state.load("OMI-5"), "attempts": 3, "engineer_session": "s-1",
                                  "engineer_session_harness": "claudecode", "reviewer_session": "r-1",
                                  "base_sha": "b0", "named_profile": "engineer-deep", "last_stop": "findings",
                                  "excused_files": ["a.py"]})

    def split(self):
        def remove_group(key):
            self.events.append(f"remove_group {key}")
            if self.cleanup_error:
                raise self.cleanup_error

        def check_design(key):
            if self.design_error:
                raise self.design_error
            self.events.append(f"check_design {key}")
        agents = SimpleNamespace(check_design=check_design, rescue=lambda key: self.events.append(f"rescue {key}"),
                                 record_runs=lambda key: self.events.append(f"record_runs {key}"),
                                 last_run=lambda key, role: self.last)
        ports = pipeline_fake_ports(board=self.board, state=self.state, runs=self.runs, agents=agents,
                                    merge_lock=self.lock, warnings=self.warnings,
                                    containers=SimpleNamespace(remove_group=remove_group))
        return split(dataclasses.replace(ports, git=self.hub), self.sq, "OMI-5")

    def test_each_refusal(self):
        # Catches: a refused split that has already made a branch or a run file, or called the board.
        def item(key, **fields):
            return lambda: self.board.items[key].update(fields)
        running = "OMI-5 is running (stage gate): wait for its stop line"
        add = 'or omi_board.py add task "<title>" --parent OMI-5 --file modify:<path>)'
        rows = [
            ("no sub-tasks", item("OMI-5", sub_tasks=[]),
             f"OMI-5 has no sub-tasks: add them first (### Task 5.1 in the plan, {add}"),
            ("no sub-tasks, no plan", item("OMI-5", sub_tasks=[], plan_task_number=None),
             f"OMI-5 has no sub-tasks: add them first (### Task <n>.1 in the plan, {add}"),
            ("queued", lambda: self.board.queued.append("OMI-5"), "OMI-5 is in the merge queue: run merge first"),
            ("not started", item("OMI-5", stage="ready"),
             "OMI-5 has no started work: its sub-tasks run as they are"),
            ("running", item("OMI-5", stage="gate"), running),
            ("started just before the lock", lambda: setattr(self.lock, "on_lock", item("OMI-5", stage="gate")),
             running),
            ("item held", lambda: self.lock.held.add("live-OMI-5"), "another command is running OMI-5"),
            ("sub-task held", lambda: self.lock.held.add("live-OMI-7"), "another command is running OMI-7"),
            ("sub-task at a stage", item("OMI-7", stage="running"), "OMI-7 has already started"),
            ("sub-task not todo", item("OMI-7", status="done", stage=None), "OMI-7 has already started"),
            ("another repo", item("OMI-7", repo="sandbox/web"),
             "OMI-7 is in repo sandbox/web, OMI-5 in sandbox/api: a split stays in one repo; "
             "set the same one with omi_board.py edit OMI-7 --repo sandbox/api"),
            ("group without a repo", item("OMI-5", repo=None),
             "OMI-7 is in repo sandbox/api, OMI-5 in none: a split stays in one repo; "
             "set the same one with omi_board.py edit OMI-7 --repo none"),
            ("design not approved", lambda: setattr(self, "design_error", SquadError("OMI-7: design not approved")),
             "OMI-7: design not approved"),
            ("missing files", lambda: self.hub.changed.extend(["c.py", "d.py"]),
             "OMI-7 misses files that OMI-5 changed: c.py, d.py; add them to its Files"),
            ("other commits", lambda: self.hub.branches.update({"task/OMI-7": "c7"}),
             "task/OMI-7 is already in the hub with other commits"),
        ]
        for name, arrange, message in rows:
            with self.subTest(name):
                self.reset()
                arrange()
                branches, held = dict(self.hub.branches), set(self.lock.held)
                with self.assertRaises(SquadError) as ctx:
                    self.split()
                self.assertEqual(str(ctx.exception), message)
                self.assertEqual(self.hub.branches, branches)
                self.assertEqual(self.runs.names("OMI-7", "*"), [])
                self.assertEqual([e for e in self.events if "diff" not in e and
                                  e not in ("check_design OMI-7", "rescue OMI-5", "record_runs OMI-5")], [])
                self.assertEqual(self.state.load("OMI-5")["engineer_session"], "s-1")
                self.assertEqual(self.lock.held, held)   # every lock it took is free again

    def test_the_first_sub_task_takes_over(self):
        # Catches: a lost session, profile or commit; an attempt counted; a run's cost recorded twice; a step
        # that changes the group before the board has handed the work over.
        self.assertEqual(self.split(), {"key": "OMI-5", "to": "OMI-7", "branch": "task/OMI-7",
                                        "file": ".omi/squad/runs/OMI-7/fix-1.md"})
        self.assertEqual(self.events, [
            "check_design OMI-7", "rescue OMI-5", "record_runs OMI-5",
            "git -c core.quotepath=false diff --no-renames --name-only develop...task/OMI-5",
            "git branch task/OMI-7 task/OMI-5", "hand-over OMI-5 OMI-7",
            "remove_group OMI-5", "git branch -D task/OMI-5"])
        self.assertEqual(self.hub.branches, {"task/OMI-7": "c5"})
        state = self.state.load("OMI-7")
        wanted = {"engineer_session": "s-1", "engineer_session_harness": "claudecode", "reviewer_session": None,
                  "base_sha": "b0", "named_profile": "engineer-deep", "excused_files": ["a.py"], "last_stop": "needs_decision",
                  "stage_before_wait": "running", "recorded": ["run-1.json"], "attempts": 0}
        self.assertEqual({name: state[name] for name in wanted}, wanted)
        self.assertEqual(json.loads(self.runs.read("OMI-7", "run-1.json")), {"meta": LAST_RUN, "stdout": ""})
        self.assertEqual(self.runs.read("OMI-7", "fix-1.md"), MESSAGE)
        group = self.state.load("OMI-5")
        self.assertEqual((group["engineer_session"], group["reviewer_session"]), (None, None))
        self.assertEqual(self.lock.held, set())
        self.assertEqual(self.warnings.lines, [])

    def test_the_message_names_open_findings(self):
        # Catches: the open findings of the group lost at the split, or an engineer sent to a review that is not there
        # or that is not what stopped the group.
        line = ("- The last review of OMI-5 had findings: read /runs/OMI-5/review.md and fix each one that is still "
                "open and in the Files of your task.\n")
        for last_stop, review, extra in (("findings", True, line), ("max_attempts", True, line),
                                         ("max_attempts", False, ""), ("needs_decision", True, "")):
            with self.subTest(last_stop=last_stop, review=review):
                self.reset()
                self.state.save("OMI-5", {**self.state.load("OMI-5"), "last_stop": last_stop})
                if review:
                    self.runs.write("OMI-5", "review.md", "a.py:L1: risk: unchecked error\n")
                self.split()
                self.assertEqual(self.runs.read("OMI-7", "fix-1.md"), MESSAGE + extra)

    def test_a_failed_hand_over_is_undone(self):
        # Catches: a lock held by another item leaving the sub-task with a branch and run files of its own, so that
        # the next split is refused.
        self.board.error = SquadError("locked: a.py (OMI-9)")
        before = self.state.load("OMI-5")
        with self.assertRaises(SquadError) as ctx:
            self.split()
        self.assertEqual(str(ctx.exception), "locked: a.py (OMI-9)")
        self.assertEqual(self.hub.branches, {"task/OMI-5": "c5"})
        self.assertEqual(self.runs.names("OMI-7", "*"), [])
        self.assertEqual(self.state.load("OMI-5"), before)
        self.assertNotIn("remove_group OMI-5", self.events)
        self.assertEqual(self.lock.held, set())

    def test_a_branch_already_there_is_kept_by_the_undo(self):
        # Catches: the undo deleting a branch at the same commit that the split did not make, or `git branch` run on it.
        self.hub.branches["task/OMI-7"] = "c5"
        self.board.error = SquadError("locked: a.py (OMI-9)")
        with self.assertRaises(SquadError):
            self.split()
        self.assertEqual(self.hub.branches, {"task/OMI-5": "c5", "task/OMI-7": "c5"})
        self.assertNotIn("git branch task/OMI-7 task/OMI-5", self.events)

    def test_a_failed_cleanup_is_a_warning(self):
        # Catches: a Docker hiccup after the hand-over reported as a failed split, or the group keeping the session
        # whose transcript its later cleanup deletes.
        self.cleanup_error = InfraError("docker rm: daemon busy")
        self.assertEqual(self.split()["to"], "OMI-7")
        self.assertEqual(self.warnings.lines,
                         ["OMI-5: not cleaned up after the split: docker rm: daemon busy"])
        self.assertIsNone(self.state.load("OMI-5")["engineer_session"])
        self.assertEqual(self.hub.branches["task/OMI-7"], "c5")

    def test_without_a_branch_only_the_session_moves(self):
        # Catches: an item stopped before its first push failing on a branch the hub does not have, or a run file
        # without a run.
        self.hub.branches.clear()
        self.last = None
        self.split()
        self.assertEqual(self.events, ["check_design OMI-7", "rescue OMI-5", "record_runs OMI-5",
                                       "hand-over OMI-5 OMI-7", "remove_group OMI-5"])
        self.assertEqual(self.warnings.lines, [])
        self.assertEqual(self.runs.names("OMI-7", "*"), ["fix-1.md", "state.json"])
        state = self.state.load("OMI-7")
        self.assertEqual((state["engineer_session"], state["recorded"]), ("s-1", []))


if __name__ == "__main__":
    unittest.main()
