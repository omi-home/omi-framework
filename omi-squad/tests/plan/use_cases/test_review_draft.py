"""The review of a draft plan (plan/use_cases/review_draft), on fakes of its ports."""
import dataclasses
import types
import unittest

from fake_ports import FakeFiles, FakeMergeLock, PlanFakeBoard, PlanFakeRepos, plan_fake_ports
from omi_squad.agents.domain.report import Outcome
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.plan.use_cases.review_draft import review_draft
from omi_squad.shared.domain.errors import InfraError, SquadError

PLAN, REPO, KEY = "docs/plans/p.md", "sandbox/api", "OMI-9"
TITLE = f"Plan reviews of {REPO}"
RISK = "plan.md:L5: risk: a caller in b.go is in no Files"
HOW = "to answer in a file, one line each: '<number>: fixed' or '<number>: rejected: <reason>'"
FOUND = {"number": 1, "line_start": 5, "task_number": 2, "severity": "risk", "text": "no caller", "answer": None}
NO_TASK = {**FOUND, "number": 2, "line_start": 1, "task_number": None, "severity": "q", "text": "why?"}


def shown(next_="review", **changes):
    return {"version": 3, "next": next_, "state": "-", "findings": [], "spec": None, "designs": [], "high": False,
            "changed": {"tasks": [], "new_tasks": [], "parts": []}, **changes}


class Board(PlanFakeBoard):
    """`shows` are the answers of review-show, in order; the last one repeats."""

    def __init__(self, *shows, missing=(), tasks=(), chore=True, stage_error=None):
        super().__init__()
        self.shows, self.missing, self.tasks = list(shows) or [shown()], list(missing), list(tasks)
        self.items = [{"kind": "chore", "title": TITLE, "key": KEY}] if chore else []
        self.stdin, self.stage_error = {}, stage_error

    def tasks_of_plan(self, plan_rel):
        return self.tasks

    def call(self, *args, stdin=None):
        self.calls.append(("call", args))
        name = args[1] if args[0] == "doc" else args[0]
        self.stdin[name] = stdin
        if name == "files-check":
            return {"missing": self.missing, "warnings": ["Task 1: big"]}
        if name == "review-show":
            return self.shows.pop(0) if len(self.shows) > 1 else self.shows[0]
        if name == "show":
            return {"content": f"text of v{args[args.index('--version') + 1]}\n"}
        return {"list": self.items, "add": {"key": KEY}}.get(name)

    def move_stage(self, key, stage):
        self.calls.append(("move_stage", key, stage))
        if self.stage_error and stage == "done":
            raise self.stage_error
        return {}

    def named(self, name):
        return [args for kind, args, *_ in self.calls if kind == "call" and name in args[:2]]

    def stages(self):
        return [call[1:] for call in self.calls if call[0] == "move_stage"]


class Repos(PlanFakeRepos):
    error, warnings = None, ()

    def __init__(self, events=None):
        super().__init__()
        self.events = events if events is not None else []

    def push_base(self, repo):
        self.events.append(("push_base", repo))
        super().push_base(repo)

    def plan_check(self, plan_rel, tasks):
        self.checked = tasks
        if self.error:
            raise SquadError(self.error)
        return list(self.warnings)


class Images:
    def __init__(self, events=None, error=None):
        self.events, self.error = events if events is not None else [], error

    def ensure_image(self):
        self.events.append(("ensure_image",))
        if self.error:
            raise self.error
        return "omi-agent-fake:0"


class Runs(FakeFiles):
    def copy_design(self, key, rel):
        self.files.add(self.path(key, f"design/{rel.rsplit('/', 1)[-1]}/index.html"))


class Agents:
    """A reviewer that writes `review` (None: nothing); `outcome` None is a run that collect reads as ok."""

    def __init__(self, runs, review="No findings.\n", outcome=None, error=None):
        self.runs, self.review, self.outcome, self.error = runs, review, outcome, error
        self.started = []

    def agent_run(self, key, **kwargs):
        self.started.append((key, kwargs))
        self.files = dict(self.runs.runs.get(key, {}))
        if self.error:
            raise self.error
        if self.review is not None:
            self.runs.write(key, "review.md", self.review)
        return self.outcome

    def collect(self, key):
        return Outcome("ok", "")

    def last_run(self, key, role):
        return {"profile": f"last-{role}"}


class Containers:
    def __init__(self, error=None):
        self.removed, self.error = [], error

    def remove_group(self, owner):
        self.removed.append(owner)
        if self.error and len(self.removed) > 1:
            raise self.error


class ReviewDraft(unittest.TestCase):
    def setUp(self):
        self.build(Board())

    def build(self, board, *, runs=None, workspace=None, held=(), containers=None, image_error=None, **agent):
        self.events = []
        self.board, self.repos, self.locks = board, Repos(self.events), FakeMergeLock(held)
        self.runs = Runs(runs=runs, workspace=workspace)
        self.agents, self.containers = Agents(self.runs, **agent), containers or Containers()
        self.images = Images(self.events, image_error)
        self.sq = types.SimpleNamespace(constraints=None)

    def review(self, answers=None):
        p = plan_fake_ports(board=self.board, repos=self.repos, containers=self.containers, agents=self.agents,
                            runs=self.runs, locks=self.locks, images=self.images)
        return review_draft(p, self.sq, PLAN, REPO, answers)

    def stop(self, answers=None):
        return self.review(answers)[0]

    def assert_nothing_ran(self):
        self.assertEqual([], self.agents.started)
        self.assertEqual([], self.board.stages())
        self.assertEqual([], self.repos.pushed)
        self.assertEqual([], self.containers.removed)

    def assert_cleaned(self):
        self.assertEqual([KEY, KEY], self.containers.removed)
        self.assertEqual((KEY, "done"), self.board.stages()[-1])
        self.assertEqual(set(), self.locks.held)

    # Step 1: the script checks

    def test_a_files_check_finding_stops_before_any_write(self):
        self.build(Board(missing=[{"task": 1, "line": "Task 1: a_test.go is missing"}]))
        self.repos.error = "Task 1: outside the layout"
        self.assertEqual((Stop(PLAN, "plan_check", "Task 1: a_test.go is missing\nTask 1: outside the layout"),
                          ["Task 1: big"]), self.review(answers="1: fixed\n"))
        self.assertEqual([("files-check", PLAN, "--repo", REPO)],
                         [args for kind, args in self.board.calls if kind == "call"])
        self.assert_nothing_ran()

    def test_a_plan_check_refusal_stops(self):
        self.repos.error = "Task 1: outside the layout"
        self.assertEqual(Stop(PLAN, "plan_check", "Task 1: outside the layout"), self.stop())
        self.assert_nothing_ran()

    def test_findings_of_closed_tasks_are_left_out(self):
        tasks = [{"plan_task_number": 1, "status": "done", "repo": REPO},
                 {"plan_task_number": 2, "status": "cancelled", "repo": REPO},
                 {"plan_task_number": 3, "status": "todo", "repo": REPO}]
        self.build(Board(tasks=tasks, missing=[{"task": n, "line": f"line {n}"} for n in (1, 2, 3)]))
        self.assertEqual("line 3", self.stop().detail)
        self.assertEqual(tasks, self.repos.checked)

    def test_a_closed_sub_task_is_not_checked(self):
        tasks = [{"plan_task_number": 1, "status": "done", "repo": REPO},
                 {"plan_task_number": "1.1", "status": "done", "repo": REPO}]
        missing = [{"task": n, "line": f"line {n}"} for n in (1, "1.1", "1.2")]
        self.build(Board(tasks=tasks, missing=missing),
                   workspace={PLAN: "### Task 1: a\n### Task 1.1: b\n### Task 1.2: c\n"})
        self.assertEqual("line 1.2", self.stop().detail)
        self.assertEqual([*tasks, {"repo": REPO, "status": "todo", "plan_task_number": "1.2"}],
                         self.repos.checked)

    def test_a_plan_not_imported_is_checked_whole(self):
        self.stop()
        self.assertEqual([{"repo": REPO, "status": "todo"}], self.repos.checked)

    def checked(self, statuses, plan):
        """What plan_check gets for imported tasks 1, 2, ... of these statuses and the plan's text."""
        tasks = [{"plan_task_number": n, "status": status, "repo": REPO} for n, status in enumerate(statuses, 1)]
        self.build(Board(tasks=tasks), workspace={PLAN: plan})
        self.stop()
        return [(t["plan_task_number"], t["status"], t["repo"]) for t in self.repos.checked]

    def test_a_task_not_imported_yet_is_checked_too(self):
        plan = "### Task 1: a\n### Task 2: b\n### Task 3: c\n"
        self.assertEqual([(1, "todo", REPO), (2, "todo", REPO), (3, "todo", REPO)],
                         self.checked(["todo", "todo"], plan))
        self.assertEqual([(1, "done", REPO), (2, "done", REPO), (3, "todo", REPO)],
                         self.checked(["done", "done"], plan))

    def test_a_task_heading_in_a_code_fence_is_no_task(self):
        self.assertEqual([(1, "todo", REPO)], self.checked(["todo"], "### Task 1: a\n```\n### Task 9: x\n```\n"))

    def test_plan_check_warnings_come_after_the_size_warnings(self):
        self.repos.warnings = ["Review the layout", "Task 2: check the rules"]
        self.assertEqual(["Task 1: big", "Review the layout", "Task 2: check the rules"], self.review()[1])
        self.assertEqual("clean", self.stop().kind)

    # Steps 2 and 3: the answers, and what the board says is next

    def test_next_none_is_reviewed_with_no_agent(self):
        self.build(Board(shown("none", state="answered")))
        self.assertEqual((Stop(PLAN, "reviewed", "answered"), ["Task 1: big"]), self.review())
        self.assert_nothing_ran()

    def test_next_answer_lists_the_findings_with_no_agent(self):
        self.build(Board(shown("answer", findings=[FOUND, NO_TASK])))
        self.assertEqual(Stop(PLAN, "findings", f"2 {HOW}\n1. plan.md:L5 [Task 2] risk: no caller\n"
                                                "2. plan.md:L1 q: why?"), self.stop())
        self.assert_nothing_ran()

    def test_answers_are_recorded_before_the_board_is_asked(self):
        self.build(Board(shown("none")))
        self.stop(answers="1: fixed\n")
        names = [args[1] for args in self.board.named("doc")]
        self.assertEqual(["review-answer", "review-show"], names)
        self.assertEqual([("doc", "review-answer", PLAN, "--from", "-")], self.board.named("review-answer"))
        self.assertEqual("1: fixed\n", self.board.stdin["review-answer"])

    def test_no_answers_record_none(self):
        self.stop()
        self.assertEqual([], self.board.named("review-answer"))

    def test_none_and_answer_free_the_lock_with_no_container_or_stage(self):
        for show in (shown("none", state="answered"), shown("answer", findings=[FOUND])):
            with self.subTest(next_=show["next"]):
                self.build(Board(show))
                self.stop()
                self.assert_nothing_ran()
                self.assertEqual([], self.images.events)
                self.assertEqual(set(), self.locks.held)

    def test_a_held_lock_refuses_even_with_answers(self):
        self.build(Board(), held=[f"live-{KEY}"])
        with self.assertRaises(SquadError) as ctx:
            self.stop(answers="1: fixed\n")
        self.assertEqual(f"{REPO}: a plan review of this repo is already running; wait for its stop line",
                         str(ctx.exception))
        self.assertEqual([], self.board.named("review-answer"))
        self.assertEqual([], self.board.named("review-show"))
        self.assertEqual([], self.events)
        self.assertEqual({f"live-{KEY}"}, self.locks.held)
        self.assert_nothing_ran()

    # The run

    def test_the_image_is_made_before_push_base(self):
        self.stop()
        self.assertEqual([("ensure_image",), ("push_base", REPO)], self.events[:2])

    def test_an_infra_error_from_the_image_build_stops_before_push_base(self):
        self.build(Board(), image_error=InfraError("docker down"))
        with self.assertRaisesRegex(InfraError, "docker down"):
            self.stop()
        self.assertEqual([("ensure_image",)], self.events)
        self.assertEqual([KEY], self.containers.removed)
        self.assertEqual((KEY, "done"), self.board.stages()[-1])
        self.assertEqual(set(), self.locks.held)

    def test_round_1_runs_a_medium_reviewer_and_records_clean(self):
        self.assertEqual((Stop(PLAN, "clean", ""), ["Task 1: big"]), self.review())
        (key, run), = self.agents.started
        fresh = run.pop("fresh")
        self.assertEqual((KEY, {"kind": "rev", "role": "reviewer", "level": "medium", "finish": False,
                                "prefer": None}), (key, run))
        harness = types.SimpleNamespace(build_cmd=lambda *args: args)
        self.assertEqual((f"/runs/{KEY}/review-request.md", "reviewer", "m", "e"), fresh(harness, "m", "e"))
        self.assertEqual([("doc", "review-add", PLAN, "--version", "3", "--round", "1", "--from", "-")],
                         self.board.named("review-add"))
        self.assertEqual([(KEY, "review"), (KEY, "done")], self.board.stages())
        self.assertEqual([REPO], self.repos.pushed)
        self.assertEqual([], self.board.named("add"))
        self.assert_cleaned()

    def test_a_high_plan_gets_a_high_reviewer(self):
        self.build(Board(shown(high=True)))
        self.stop()
        self.assertEqual("high", self.agents.started[0][1]["level"])

    def test_round_2_prefers_the_last_profile_and_reads_the_answers(self):
        self.build(Board(shown("round2", findings=[{**FOUND, "answer": "rejected: b.go is generated"}])))
        self.stop(answers="1: rejected: b.go is generated\n")
        self.assertEqual("last-reviewer", self.agents.started[0][1]["prefer"])
        self.assertIn("Answer: rejected: b.go is generated", self.agents.files["review-request.md"])
        self.assertIn(("doc", "review-add", PLAN, "--version", "3", "--round", "2", "--from", "-"),
                      self.board.named("review-add"))

    def test_the_changed_parts_reach_the_request(self):
        self.build(Board(shown(changed={"tasks": [3], "new_tasks": [], "parts": []})))
        self.stop()
        self.assertIn("what they touch: Task 3.", self.agents.files["review-request.md"])

    def test_the_first_review_of_a_repo_adds_its_chore(self):
        self.build(Board(chore=False))
        self.stop()
        self.assertEqual([("add", "chore", TITLE, "--repo", REPO, "--level", "medium")], self.board.named("add"))
        self.assertEqual([("label", KEY, "plan-review")], self.board.named("label"))

    def test_a_second_review_of_the_repo_is_refused_and_writes_nothing(self):
        self.build(Board(), held=[f"live-{KEY}"], runs={KEY: {"review.md": RISK}})
        with self.assertRaises(SquadError) as ctx:
            self.stop()
        self.assertEqual(f"{REPO}: a plan review of this repo is already running; wait for its stop line",
                         str(ctx.exception))
        self.assertEqual({KEY: {"review.md": RISK}}, self.runs.runs)
        self.assertEqual({f"live-{KEY}"}, self.locks.held)
        self.assert_nothing_ran()

    def test_the_run_folder_holds_what_the_plan_has(self):
        self.build(Board(shown(spec="docs/specs/s.md", designs=["docs/design/orders"])),
                   workspace={"docs/specs/s.md": "the spec\n", "rules.md": "the rules\n"})
        self.sq.constraints = "rules.md"
        self.stop()
        files = self.agents.files
        self.assertEqual(("text of v3\n", "the spec\n", "the rules\n"),
                         (files["plan.md"], files["spec.md"], files["constraints.md"]))
        self.assertTrue(self.runs.exists(KEY, "design/orders"))
        for name in ("spec.md", "constraints.md", "design/orders/"):
            self.assertIn(f"/runs/{KEY}/{name}", files["review-request.md"])

    def test_what_the_plan_does_not_have_is_removed(self):
        self.build(Board(), runs={KEY: {"review.md": "old", "spec.md": "old", "constraints.md": "old"}})
        self.runs.copy_design(KEY, "docs/design/old")
        self.stop()
        self.assertEqual({"plan.md", "review-request.md"}, set(self.agents.files))
        self.assertFalse(self.runs.exists(KEY, "design"))

    def test_a_missing_constraints_file_is_refused(self):
        self.sq.constraints = "rules.md"
        with self.assertRaisesRegex(SquadError, "^rules.md: no such constraints file$"):
            self.stop()
        self.assertEqual([], self.agents.started)
        self.assert_cleaned()

    def test_the_version_recorded_is_the_one_shown(self):
        # Catches: main saves the plan while the reviewer runs, and the review counts for the new text.
        self.build(Board(shown(), shown("answer", version=4, findings=[FOUND])), review=RISK)
        self.stop()
        self.assertEqual("text of v3\n", self.agents.files["plan.md"])
        self.assertIn(("doc", "review-add", PLAN, "--version", "3", "--round", "1", "--from", "-"),
                      self.board.named("review-add"))

    # review.md

    def assert_not_recorded(self, kind, detail):
        self.assertEqual(Stop(PLAN, kind, detail), self.stop())
        self.assertEqual([], self.board.named("review-add"))
        self.assert_cleaned()

    def test_findings_are_recorded_and_listed(self):
        self.build(Board(shown(), shown("answer", findings=[FOUND])), review=f"{RISK}\nplan.md:L6: nit: a word\n")
        self.assertEqual(Stop(PLAN, "findings", f"1 {HOW}\n1. plan.md:L5 [Task 2] risk: no caller"), self.stop())
        self.assertEqual(RISK, self.board.stdin["review-add"].strip())
        self.assert_cleaned()

    def test_only_nits_are_clean(self):
        self.build(Board(), review="plan.md:L6: nit: a word\n")
        self.assertEqual(Stop(PLAN, "clean", ""), self.stop())
        self.assertEqual(1, len(self.board.named("review-add")))

    def test_an_earlier_finding_restated_as_fixed_is_not_recorded_again(self):
        self.build(Board(shown("round2")), review=f"No findings.\n\n## Previous findings\n{RISK} - fixed\n")
        self.assertEqual(Stop(PLAN, "clean", ""), self.stop())
        self.assertNotIn("L5", self.board.stdin["review-add"])

    def test_no_review_file_is_blocked(self):
        for review in (None, " \n"):
            with self.subTest(review=review):
                self.build(Board(), review=review, runs={KEY: {"review.md": RISK}})
                self.assert_not_recorded("blocked", "the reviewer wrote no review.md")

    def test_a_finding_with_its_task_is_recorded(self):
        self.build(Board(), review="plan.md:L5 [Task 2] risk: a caller in b.go is in no Files")
        self.assertEqual("findings", self.stop().kind)
        self.assertEqual(RISK, self.board.stdin["review-add"].strip())

    def test_a_finding_that_cannot_be_read_is_blocked(self):
        detail = (f"a finding could not be read: runs/{KEY}/review.md; to keep this review, write its findings as "
                  "'plan.md:L<a>: <bug|risk|q>: <text>' to a file and run "
                  f"'omi_board.py doc review-add {PLAN} --version 3 --round 1 --from <file>'")
        for line in ("plan.md, L5 (Task 2): bug: no such function", "plan.md:L5: bug: ", "plan.md:120: risk: y",
                     "src/a.go:L9: bug: x", "plan.md:L5 [Task 2] Bug: x"):
            with self.subTest(line=line):
                self.build(Board(), review=f"{RISK}\n{line}\n")
                self.assert_not_recorded("blocked", detail)

    def test_a_finding_that_names_no_file_is_recorded(self):
        self.build(Board(), review="L9: bug: x\n")
        self.assertEqual("findings", self.stop().kind)
        self.assertEqual("L9: bug: x\n", self.board.stdin["review-add"])

    def test_a_run_that_is_not_ok_gives_its_own_stop(self):
        self.build(Board(), review=RISK, outcome=Outcome("quota", "A rests until 10:00"))
        self.assert_not_recorded("quota", "A rests until 10:00")

    def test_an_infra_error_frees_the_lock_and_ends_the_stage(self):
        self.build(Board(), error=InfraError("docker down"))
        with self.assertRaisesRegex(InfraError, "docker down"):
            self.stop()
        self.assert_cleaned()

    def test_cleanup_errors_are_warnings_when_the_review_stopped(self):
        for error in (SquadError("squad down"), InfraError("docker down")):
            for container_error, stage_error in ((error, None), (None, error), (error, error)):
                with self.subTest(container_error=container_error, stage_error=stage_error):
                    self.build(Board(stage_error=stage_error), containers=Containers(container_error))
                    stop, warnings = self.review()
                    self.assertEqual(Stop(PLAN, "clean", ""), stop)
                    expected = [f"cleanup after the review failed: {e}" for e in (container_error, stage_error) if e]
                    self.assertEqual(["Task 1: big", *expected], warnings)
                    self.assertEqual([KEY, KEY], self.containers.removed)
                    self.assertEqual((KEY, "done"), self.board.stages()[-1])
                    self.assertEqual(set(), self.locks.held)

    def test_an_error_of_the_run_wins_over_cleanup_errors(self):
        for container_error, stage_error in ((None, None), (InfraError("docker down"), None),
                                             (None, SquadError("stage down")),
                                             (InfraError("docker down"), SquadError("stage down"))):
            with self.subTest(container_error=container_error, stage_error=stage_error):
                self.build(Board(stage_error=stage_error), containers=Containers(container_error),
                           error=InfraError("agent died"))
                with self.assertRaisesRegex(InfraError, "agent died"):
                    self.stop()
                self.assert_cleaned()

    def test_ports_without_a_review_need_no_new_port(self):
        p = plan_fake_ports()
        self.assertEqual((None, None, None, None), (p.agents, p.runs, p.locks, p.images))
        needed = {f.name for f in dataclasses.fields(p) if f.default is dataclasses.MISSING}
        self.assertEqual({"board", "git", "repos", "state", "containers"}, needed)
