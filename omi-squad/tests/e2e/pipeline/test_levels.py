"""Levels and risk pick the engineer and reviewer profiles."""
from pathlib import Path
from unittest import mock

from fake_squad import PipelineBase
from helpers import run_cli
from omi_squad.entry import wiring
from omi_squad.pipeline.use_cases import run_task
from omi_squad.pipeline.use_cases.run import run
from omi_squad.pipeline.use_cases.review import review
from omi_squad.pipeline.use_cases.review_plan import review_plan


class Levels(PipelineBase):
    def test_review_plan_asks_level_high(self):
        # Catches: the whole plan's review run on a cheaper reviewer than level high.
        run(self.ports(), self.sq, ["OMI-2"])
        self.board.pick_for = mock.Mock(wraps=self.board.pick_for)
        self.assertIsNone(review_plan(wiring.pipeline_ports(self.sq, self.board), self.sq, "docs/plans/p.md"))
        self.assertEqual({c.args for c in self.board.pick_for.call_args_list}, {("reviewer", "high")})

    def test_review_uses_a_reviewer_of_the_task_risk(self):
        # Catches: a medium-risk task reviewed by the high reviewer (or by a profile named "reviewer").
        self.board.call("edit", "OMI-3", "--risk", "medium")
        self.board.call("edit", "OMI-3", "--level", "medium")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "merged")])
        rows = self.board.call("agent-run", "list", "OMI-3")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer", "reviewer-medium"])
        review = self.fake.harness_argvs("reviewer")[0]
        self.assertEqual(review[review.index("--model") + 1], "sonnet")

    def test_medium_risk_is_reviewed_at_medium(self):
        # Catches: a medium-risk task (Level low) skipping review, or reviewed at the wrong level.
        self.board.call("edit", "OMI-2", "--risk", "medium", "--level", "low")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer-low", "reviewer-medium"])

    def test_low_risk_skips_review(self):
        # Catches: a low-risk task being reviewed.
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertEqual(self.fake.harness_argvs("reviewer"), [])

    def test_high_risk_is_reviewed_at_high_whatever_its_level(self):
        # Catches: the reviewer level following Level instead of risk.
        self.board.call("edit", "OMI-3", "--level", "medium")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        run(self.ports(), self.sq, ["OMI-3"])
        rows = self.board.call("agent-run", "list", "OMI-3")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer", "reviewer"])

    def test_pipeline_names_no_profile(self):
        # Catches: a profile name hard-coded in the pipeline (names are free: the level picks the profile).
        sources = list(Path(run_task.__file__).parents[1].rglob("*.py"))
        text = "".join(f.read_text(encoding="utf-8") for f in sources)
        named = [n for n in ('"engineer-deep"', 'profiles["reviewer"]', 'profiles["engineer"]', '"profile": "reviewer"')
                 if n in text]
        self.assertEqual(named, [])

    def test_status_prints_skills_used(self):
        # Catches: the skills a task's runs used missing from `status`.
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // x\n"},
                                                 skills=["omi-skills:execute", "omi-skills:review",
                                                         "omi-skills:review"])
        run(self.ports(), self.sq, ["OMI-2"])
        code, out, err = run_cli(self.sq.root, "status")
        self.assertEqual(code, 0, err)
        line = next(x for x in out.splitlines() if x.startswith("OMI-2"))
        self.assertRegex(line, r"in \d+ out \d+ .*skills execute×1 review×2")


if __name__ == "__main__":
    unittest.main()
