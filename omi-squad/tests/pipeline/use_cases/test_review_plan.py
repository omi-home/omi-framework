"""review_plan: the whole plan's review after its full suite, on the fake Docker."""
import dataclasses
import unittest
from unittest import mock

from pathlib import PurePosixPath
from types import SimpleNamespace

from fake_ports import FakeFiles, FakeRepos, FakeState, FakeWarnings, pipeline_fake_ports
from fake_squad import PipelineBase, ReviewAgents, result_json
from helpers import git, run_cli
from omi_squad.entry import wiring
from omi_squad.pipeline.use_cases.review_plan import review_plan
from omi_squad.pipeline.use_cases.run import run
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError, SquadError


class NoPlanReviewBoard:
    """The real board of the workspace, refusing `plan-review` calls so a test can see the warning."""

    def __init__(self, board):
        self.board = board

    def tasks_of_plan(self, plan_rel):
        return self.board.tasks_of_plan(plan_rel)

    def show(self, key):
        return self.board.show(key)

    def call(self, *args, stdin=None):
        if args and args[0] == "plan-review":
            raise SquadError("board down")
        return self.board.call(*args, stdin=stdin)


class PlanReview(PipelineBase):
    def ports(self, suite=None, remove_group=None):
        """The workspace's pipeline Ports, with a fake full suite and a fake group removal when given."""
        p = wiring.pipeline_ports(self.sq, self.board)
        if suite:
            p = dataclasses.replace(p, release_suite=mock.Mock(full_suite=suite))
        if remove_group:
            p = dataclasses.replace(p, containers=mock.Mock(wraps=p.containers, remove_group=remove_group))
        return p

    def test_review_plan_clears_stale_group(self):
        # Catches: a review-plan starting on the containers an earlier interrupted review-plan left behind.
        run(self.ports(), self.sq, ["OMI-2"])
        order = []
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        p = self.ports(suite=mock.Mock(side_effect=lambda *a, **k: order.append("suite") or (True, "ok")),
                       remove_group=mock.Mock(side_effect=lambda key: order.append(("rm", key))))
        self.assertIsNone(review_plan(p, self.sq, "docs/plans/p.md"))
        self.assertEqual(order[0], ("rm", "OMI-1"))

    def test_review_plan_diff_since_init(self):
        # Spec 6.7 step 7: one quick review of the whole plan's diff against develop at the start.
        start = RunState(self.sq).load("OMI-1")["base_sha"]
        self.assertEqual(start, git(self.fake.host, "rev-parse", "develop"))
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: nit: comment style")
        stop = review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md")
        # A nit-only plan review records its lines like a task review and does not stop.
        self.assertIsNone(stop)
        self.assertEqual([(f["severity"], f["text"]) for f in
                          self.board.finding("list", "--item", "OMI-1", "--status", "open")],
                         [("nit", "comment style")])
        request = (self.fake.runs("OMI-1") / "review-request.md").read_text(encoding="utf-8")
        self.assertIn(f"git diff {start}..origin/develop", request)
        # Catches: the reviewer judging scope blind because the plan lives outside the repo (first real run).
        self.assertIn("/runs/OMI-1/plan.md", request)
        self.assertEqual((self.fake.runs("OMI-1") / "plan.md").read_bytes(),
                         (self.sq.root / "docs/plans/p.md").read_bytes())
        self.assertEqual(self.board.show("OMI-1")["stage"], None)   # the feature item gets no stage
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        code, out, err = run_cli(self.sq.root, "review-plan", "docs/plans/p.md")
        self.assertEqual((code, out.strip()), (0, "no blocking findings (nits, if any, are findings on the board)"), err)

    def test_review_plan_writes_and_names_constraints(self):
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.sq = dataclasses.replace(self.sq, constraints="docs/constraints.md")
        (self.fake.root / "docs" / "constraints.md").write_text("- Keep tests focused.\n", encoding="utf-8")
        self.assertIsNone(review_plan(self.ports(), self.sq, "docs/plans/p.md"))
        runs = self.fake.runs("OMI-1")
        self.assertEqual((runs / "constraints.md").read_text(encoding="utf-8"), "- Keep tests focused.\n")
        request = (runs / "review-request.md").read_text(encoding="utf-8")
        self.assertIn("/runs/OMI-1/constraints.md", request)
        self.assertIn("Project Constraints and Global Constraints", request)

    def test_review_plan_removes_stale_constraints_without_key(self):
        run(self.ports(), self.sq, ["OMI-2"])
        runs = self.fake.runs("OMI-1")
        runs.mkdir(parents=True, exist_ok=True)
        (runs / "constraints.md").write_text("stale\n", encoding="utf-8")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review_plan(self.ports(), self.sq, "docs/plans/p.md"))
        self.assertFalse((runs / "constraints.md").exists())
        self.assertNotIn("Project Constraints", (runs / "review-request.md").read_text(encoding="utf-8"))

    def test_review_plan_missing_constraints_raises(self):
        run(self.ports(), self.sq, ["OMI-2"])
        self.sq = dataclasses.replace(self.sq, constraints="docs/constraints.md")
        with self.assertRaisesRegex(SquadError, "constraints"):
            review_plan(self.ports(), self.sq, "docs/plans/p.md")

    def test_review_plan_copies_the_designs(self):
        # Catches: the plan review's reviewer opening no design folder, or naming one folder once per task.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.call("link", "OMI-2", "design", "docs/design/shop/index.html")
        self.board.call("link", "OMI-3", "design", "docs/design/shop/detail.html")
        shop = self.sq.root / "docs" / "design" / "shop"
        shop.mkdir(parents=True)
        (shop / "index.html").write_text("index\n", encoding="utf-8")
        (shop / "detail.html").write_text("detail\n", encoding="utf-8")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        runs = self.fake.runs("OMI-1")
        self.assertEqual((runs / "design" / "shop" / "index.html").read_text(encoding="utf-8"), "index\n")
        self.assertEqual((runs / "design" / "shop" / "detail.html").read_text(encoding="utf-8"), "detail\n")
        request = (runs / "review-request.md").read_text(encoding="utf-8")
        line = "The approved design: /runs/OMI-1/design/shop/. Compare the change with it."
        self.assertEqual(request.count(line), 1)
        self.assertIn(f"The plan: /runs/OMI-1/plan.md.\n{line}\n", request)

    def test_review_plan_without_design_has_no_line(self):
        # Catches: a review request naming a design when no task links one, or a stray design folder.
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        runs = self.fake.runs("OMI-1")
        self.assertFalse((runs / "design").exists())
        self.assertNotIn("The approved design", (runs / "review-request.md").read_text(encoding="utf-8"))

    def test_review_plan_drops_an_older_design(self):
        # Catches: the design of an earlier review of the same plan staying in the run folder.
        run(self.ports(), self.sq, ["OMI-2"])
        old = self.fake.runs("OMI-1") / "design" / "old"
        old.mkdir(parents=True)
        (old / "index.html").write_text("old\n", encoding="utf-8")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        self.assertFalse((self.fake.runs("OMI-1") / "design").exists())

    def test_review_plan_missing_design_raises(self):
        # Catches: a linked design folder that is gone not stopping the review before the reviewer runs.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.call("link", "OMI-2", "design", "docs/design/shop/index.html")
        with self.assertRaisesRegex(SquadError, r"docs/design/shop: no such design folder"):
            review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md")
        self.assertEqual(self.fake.harness_argvs("reviewer"), [])
        self.assertIsNone(self.board.show("OMI-1")["plan_review"])

    def test_review_plan_leaves_out_designs_of_cancelled_tasks(self):
        # Catches: a cancelled task's design folder copied (or stopping the review when it is gone), and
        # a cancelled task's design named beside a live task's design.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.call("link", "OMI-3", "design", "docs/design/old/index.html")
        self.board.call("move", "OMI-3", "--status", "cancelled", "--reason", "no longer needed")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        runs = self.fake.runs("OMI-1")
        self.assertFalse((runs / "design").exists())
        self.assertNotIn("The approved design", (runs / "review-request.md").read_text(encoding="utf-8"))
        self.board.call("link", "OMI-2", "design", "docs/design/shop/index.html")
        shop = self.sq.root / "docs" / "design" / "shop"
        shop.mkdir(parents=True)
        (shop / "index.html").write_text("index\n", encoding="utf-8")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        self.assertFalse((runs / "design" / "old").exists())
        self.assertEqual((runs / "design" / "shop" / "index.html").read_text(encoding="utf-8"), "index\n")
        request = (runs / "review-request.md").read_text(encoding="utf-8")
        self.assertIn("The approved design: /runs/OMI-1/design/shop/. Compare the change with it.", request)
        self.assertNotIn("/design/old/", request)

    def test_review_plan_nit_only_does_not_stop(self):
        # Catches: review-plan stopping at findings for a nit-only review instead of recording and clearing.
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: nit: comment style")
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        self.assertEqual([(f["severity"], f["text"]) for f in
                          self.board.finding("list", "--item", "OMI-1", "--status", "open")],
                         [("nit", "comment style")])

    def test_review_plan_stops_on_fix_verdict_with_unreadable_finding(self):
        # Catches: a plan review saying fix over a line no pattern reads passing as clean.
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("**Verdict: fix**\n\na.go line 1 - risk - x")
        stop = review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-1", "findings"))

    def test_review_plan_stops_on_failing_full_suite(self):
        # Catches: the whole plan's review spending tokens on a develop whose full suite is already red.
        run(self.ports(), self.sq, ["OMI-2"])
        p = self.ports(suite=mock.Mock(return_value=(False, "test-squad: FAIL exit 1")))
        stop = review_plan(p, self.sq, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-1", "suite_fail"))
        self.assertIn("test-squad: FAIL exit 1", stop.detail)
        self.assertEqual(self.fake.harness_argvs("reviewer"), [])
        self.assertEqual(self.board.show("OMI-1")["stage"], None)

    def test_review_plan_suite_runs_in_plan_group_and_is_removed(self):
        # Catches: review-plan's suite using the release group, or leaking its own container when the suite raises.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.call("plan-review", "OMI-1", "running")
        suite, rm = mock.Mock(side_effect=InfraError("docker down")), mock.Mock()
        with self.assertRaises(InfraError):
            review_plan(self.ports(suite=suite, remove_group=rm), self.sq, "docs/plans/p.md")
        self.assertEqual(suite.call_args.kwargs["owner"], "OMI-1")
        self.assertEqual([c.args for c in rm.call_args_list], [("OMI-1",)] * 2)   # the stale clear, then the finally
        self.assertNotIn("release", [c.args[0] for c in rm.call_args_list])
        self.assertIsNone(self.board.show("OMI-1")["plan_review"])

    def test_review_plan_stale_group_error_records_none(self):
        # Catches: the first remove_group raising before the inner try, leaving the plan review running.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.call("plan-review", "OMI-1", "running")
        calls = []

        def remove_group(key):
            calls.append(key)
            if len(calls) == 1:
                raise InfraError("docker down")

        with self.assertRaisesRegex(InfraError, "docker down"):
            review_plan(self.ports(remove_group=mock.Mock(side_effect=remove_group)), self.sq, "docs/plans/p.md")
        self.assertIsNone(self.board.show("OMI-1")["plan_review"])

    def test_review_plan_runs_reviewer_after_passing_suite(self):
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        suite = mock.Mock(return_value=(True, "test-squad: ok"))
        self.assertIsNone(review_plan(self.ports(suite=suite), self.sq, "docs/plans/p.md"))
        suite.assert_called_once()
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)

    def test_review_plan_records_running_then_clean(self):
        # Catches: the parent's plan review not showing running while the reviewer works, or not clean after.
        run(self.ports(), self.sq, ["OMI-2"])
        seen = []
        write = self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: (seen.append(self.board.show("OMI-1")["plan_review"]),
                                                       write(slot, argv, cwd))[1]
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        self.assertEqual(seen, [{"state": "running", "findings": None}])
        self.assertEqual(self.board.show("OMI-1")["plan_review"], {"state": "clean", "findings": None})

    def test_review_plan_records_open_with_blocking_finding_count(self):
        # Catches: a findings stop recording open without the number of bug, risk and q lines.
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes(
            "a.go:L1: bug: one\nb.go:L2: risk: two\nc.go:L3: q: three\nd.go:L4: nit: not counted")
        stop = review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-1", "findings"))
        self.assertEqual(self.board.show("OMI-1")["plan_review"], {"state": "open", "findings": 3})

    def test_review_plan_records_none_on_failing_suite(self):
        # Catches: a red full suite leaving the parent's plan review running.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.call("plan-review", "OMI-1", "running")
        p = self.ports(suite=mock.Mock(return_value=(False, "test-squad: FAIL exit 1")))
        stop = review_plan(p, self.sq, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-1", "suite_fail"))
        self.assertIsNone(self.board.show("OMI-1")["plan_review"])

    def test_review_plan_records_none_on_other_stop(self):
        # Catches: a reviewer that wrote no review.md leaving the parent's plan review running.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.call("plan-review", "OMI-1", "running")
        self.fake.reviewer = lambda slot, argv, cwd: result_json(session="r-1")
        stop = review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-1", "blocked"))
        self.assertIsNone(self.board.show("OMI-1")["plan_review"])

    def test_review_plan_board_failure_warns_and_keeps_the_stop(self):
        # Catches: a board refusing plan-review ending the review or changing its stop.
        run(self.ports(), self.sq, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: risk: unchecked")
        warnings = FakeWarnings()
        p = dataclasses.replace(wiring.pipeline_ports(self.sq, self.board),
                                board=NoPlanReviewBoard(self.board), warnings=warnings)
        stop = review_plan(p, self.sq, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-1", "findings"))
        self.assertEqual(len(warnings.lines), 2)
        self.assertTrue(all("board down" in line for line in warnings.lines))


class PlanBoard:
    def __init__(self, links=None):
        self.calls = []
        self.links = list(links or [])

    def show(self, key):
        return {"key": key, "links": self.links}

    def tasks_of_plan(self, plan_rel):
        return [{"key": "OMI-2", "parent": "OMI-1", "repo": "sandbox/api", "links": []}]

    def call(self, *args, stdin=None):
        self.calls.append(args)
        return None


class PlanCopyInMemory(unittest.TestCase):
    """The plan copy, the old review's removal and the request reach the run folder only through `p.runs`."""

    def _review(self, runs, board=None):
        p = pipeline_fake_ports(board=board or PlanBoard(), state=FakeState({"OMI-1": {"base_sha": "b0"}}),
                                runs=runs, repos=FakeRepos("sandbox/api"),
                                containers=SimpleNamespace(remove_group=lambda owner: None),
                                release_suite=SimpleNamespace(full_suite=lambda sq, repo, owner: (False, "red")))
        return review_plan(p, SimpleNamespace(base_branch="develop", constraints=None, apps=[]),
                           "docs/plans/p.md")

    def test_review_plan_writes_and_names_criteria_of_the_plan(self):
        # Catches: the plan review checking the diff without the written acceptance criteria.
        runs = FakeFiles(runs={"OMI-1": {}},
                         workspace={"docs/plans/p.md": "# Plan\n\n## Acceptance criteria\n"
                                                       "- First one\n- Second one\n"})
        board = PlanBoard(links=[{"kind": "plan", "target": "docs/plans/p.md"}])
        self.assertEqual(self._review(runs, board).kind, "suite_fail")
        self.assertEqual(runs.read("OMI-1", "criteria.md"), "- First one\n- Second one\n")
        request = runs.read("OMI-1", "review-request.md")
        self.assertIn("The plan: /runs/OMI-1/plan.md.\nThe acceptance criteria: /runs/OMI-1/criteria.md.", request)
        self.assertIn("For each one, check that the code does it for every variant it covers "
                      "(harness, stack, system, role); one it does not is a `bug`.", request)

    def test_review_plan_writes_criteria_of_the_linked_spec(self):
        # Catches: taking the plan's Goal instead of the linked spec's acceptance criteria.
        runs = FakeFiles(runs={"OMI-1": {}},
                         workspace={"docs/plans/p.md": "# Plan\n\n**Goal:** Plan goal.\n",
                                    "docs/specs/s.md": "## Acceptance criteria\n- Spec one\n- Spec two\n"})
        board = PlanBoard(links=[{"kind": "plan", "target": "docs/plans/p.md"},
                                 {"kind": "spec", "target": "docs/specs/s.md"}])
        self.assertEqual(self._review(runs, board).kind, "suite_fail")
        self.assertEqual(runs.read("OMI-1", "criteria.md"), "- Spec one\n- Spec two\n")
        self.assertIn("The acceptance criteria: /runs/OMI-1/criteria.md.",
                      runs.read("OMI-1", "review-request.md"))

    def test_review_plan_without_criteria_has_no_file_or_line(self):
        # Catches: a review request naming criteria.md when no linked document has acceptance criteria.
        for links, workspace in (
            ([{"kind": "plan", "target": "docs/plans/p.md"}], {"docs/plans/p.md": "# Plan\n\n**Goal:** Plan goal.\n"}),
            ([], {"docs/plans/p.md": "# Plan\n"}),
        ):
            with self.subTest(links=links):
                runs = FakeFiles(runs={"OMI-1": {}}, workspace=workspace)
                self.assertEqual(self._review(runs, PlanBoard(links)).kind, "suite_fail")
                self.assertIsNone(runs.read("OMI-1", "criteria.md"))
                self.assertNotIn("criteria.md", runs.read("OMI-1", "review-request.md"))

    def test_review_plan_removes_stale_criteria_without_criteria(self):
        # Catches: an earlier run's criteria.md staying beside a plan that now has no acceptance criteria.
        runs = FakeFiles(runs={"OMI-1": {"criteria.md": "stale\n"}},
                         workspace={"docs/plans/p.md": "# Plan\n"})
        self.assertEqual(self._review(runs).kind, "suite_fail")
        self.assertIsNone(runs.read("OMI-1", "criteria.md"))
        self.assertNotIn("criteria.md", runs.read("OMI-1", "review-request.md"))

    def test_plan_copied_and_old_review_removed(self):
        # Catches: the reviewer seeing an old review.md, or no copy of the plan in runs/<KEY>/plan.md.
        runs = FakeFiles(runs={"OMI-1": {"review.md": "old\n"}}, workspace={"docs/plans/p.md": "# Plan\n"})
        p = pipeline_fake_ports(board=PlanBoard(), state=FakeState({"OMI-1": {"base_sha": "b0"}}), runs=runs,
                                repos=FakeRepos("sandbox/api"),
                                containers=SimpleNamespace(remove_group=lambda owner: None),
                                release_suite=SimpleNamespace(full_suite=lambda sq, repo, owner: (False, "red")))
        stop = review_plan(p, SimpleNamespace(base_branch="develop", constraints=None, apps=[]),
                           "docs/plans/p.md")
        self.assertEqual((stop.kind, stop.detail), ("suite_fail", "OMI-1: full suite fails on develop:\nred"))
        self.assertEqual(runs.read("OMI-1", "plan.md"), "# Plan\n")
        self.assertIsNone(runs.read("OMI-1", "review.md"))
        request = runs.read("OMI-1", "review-request.md")
        self.assertTrue(request.startswith("# Plan review: docs/plans/p.md\n"))
        self.assertIn("`git diff b0..origin/develop`", request)

    def test_missing_plan_file_raises_and_writes_no_plan(self):
        # Catches: a missing plan file silently reviewed (or a partial plan.md written before the check).
        runs = FakeFiles(runs={"OMI-1": {}}, workspace={})
        p = pipeline_fake_ports(board=PlanBoard(), state=FakeState({"OMI-1": {"base_sha": "b0"}}), runs=runs,
                                repos=FakeRepos("sandbox/api"),
                                containers=SimpleNamespace(remove_group=lambda owner: None),
                                release_suite=SimpleNamespace(full_suite=lambda sq, repo, owner: (False, "red")))
        with self.assertRaises(SquadError) as raised:
            review_plan(p, SimpleNamespace(base_branch="develop", constraints=None, apps=[]), "docs/plans/p.md")
        self.assertIn("no such plan file", str(raised.exception))
        self.assertIsNone(runs.read("OMI-1", "plan.md"))

    def test_the_feature_when_the_first_task_is_a_sub_task(self):
        # Catches: taking `tasks[0]["parent"]` (the group) as the feature when tasks start with a sub-task.
        class SubTaskBoard(PlanBoard):
            def tasks_of_plan(self, plan_rel):
                return [{"key": "OMI-3", "parent": "OMI-2", "repo": "sandbox/api", "links": []},
                        {"key": "OMI-2", "parent": "OMI-1", "repo": "sandbox/api", "links": []}]

        runs = FakeFiles(runs={"OMI-1": {}}, workspace={"docs/plans/p.md": "# Plan\n"})
        board = SubTaskBoard()
        p = pipeline_fake_ports(
            board=board, state=FakeState({"OMI-1": {"base_sha": "b0"}, "OMI-2": {"base_sha": "b0"}}),
            runs=runs, repos=FakeRepos("sandbox/api"),
            containers=SimpleNamespace(remove_group=lambda owner: None),
            release_suite=SimpleNamespace(full_suite=lambda sq, repo, owner: (False, "red")))
        stop = review_plan(p, SimpleNamespace(base_branch="develop", constraints=None, apps=[]), "docs/plans/p.md")
        self.assertEqual((stop.kind, stop.detail), ("suite_fail", "OMI-1: full suite fails on develop:\nred"))
        self.assertEqual(board.calls[0], ("plan-review", "OMI-1", "none"))
        self.assertEqual(runs.read("OMI-1", "plan.md"), "# Plan\n")


RELATED_VERIFY = [{"run": "pytest -q", "related": {"run": "pytest -q {tests}", "match": "tests/**/test_*.py"}}]


def related_sq():
    return SimpleNamespace(root=PurePosixPath("/w"), base_branch="develop", constraints=None,
                           apps=[{"path": "sandbox/api", "verify": RELATED_VERIFY}])


class FakeGit:
    def __init__(self, sha="sha1"):
        self.sha, self.calls = sha, []

    def run(self, repo, *args, check=True):
        self.calls.append((str(repo), args, check))
        return self.sha


class ReuseStoredSuite(unittest.TestCase):
    def _ports(self, state, suite, agents, runs):
        board = PlanBoard()
        p = pipeline_fake_ports(board=board, state=FakeState({"OMI-1": {"base_sha": "b0"}, **state}),
                                runs=runs, containers=SimpleNamespace(remove_group=lambda owner: None),
                                release_suite=SimpleNamespace(full_suite=suite), agents=agents,
                                warnings=FakeWarnings())
        return dataclasses.replace(p, repos=FakeRepos("sandbox/api"), git=FakeGit("sha1")), board

    def _runs(self):
        return FakeFiles(workspace={"docs/plans/p.md": "# Plan\n"})

    def test_stored_green_suite_for_develop_is_reused(self):
        # Catches: review-plan running the full suite again on the commit the last idle run just passed.
        suite, runs = mock.Mock(return_value=(True, "pytest -q: ok")), self._runs()
        agents = ReviewAgents(runs, review="No findings.")
        state = {"suite-sandbox--api": {"sha": "sha1", "ok": True, "green": "sha1"}}
        p, board = self._ports(state, suite, agents, runs)
        self.assertIsNone(review_plan(p, related_sq(), "docs/plans/p.md"))
        suite.assert_not_called()
        self.assertEqual(board.calls, [("plan-review", "OMI-1", "running"), ("plan-review", "OMI-1", "clean")])
        self.assertEqual(len(agents.runs_called), 1)

    def test_stored_red_suite_for_develop_runs_the_suite(self):
        # Catches: reusing a stored red result (which keeps no failure text) instead of running the suite.
        suite, runs = mock.Mock(return_value=(False, "pytest -q: FAIL exit 1")), self._runs()
        agents = ReviewAgents(runs, review="No findings.")
        state = {"suite-sandbox--api": {"sha": "sha1", "ok": False, "green": None}}
        p, board = self._ports(state, suite, agents, runs)
        stop = review_plan(p, related_sq(), "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind, stop.detail),
                         ("OMI-1", "suite_fail", "OMI-1: full suite fails on develop:\npytest -q: FAIL exit 1"))
        suite.assert_called_once()
        self.assertEqual(board.calls, [("plan-review", "OMI-1", "none")])
        self.assertEqual(agents.runs_called, [])

    def test_stored_result_of_another_commit_runs_the_suite(self):
        # Catches: reusing a stored result when develop has moved past its sha.
        suite, runs = mock.Mock(return_value=(True, "pytest -q: ok")), self._runs()
        agents = ReviewAgents(runs, review="No findings.")
        state = {"suite-sandbox--api": {"sha": "sha0", "ok": True, "green": "sha0"}}
        p, board = self._ports(state, suite, agents, runs)
        self.assertIsNone(review_plan(p, related_sq(), "docs/plans/p.md"))
        suite.assert_called_once()
        self.assertEqual(len(agents.runs_called), 1)


if __name__ == "__main__":
    unittest.main()
