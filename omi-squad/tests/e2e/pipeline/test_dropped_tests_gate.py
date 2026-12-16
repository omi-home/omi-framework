"""A gate `tests` refusal through the whole pipeline: the engineer's gate-fail round, then the task merges."""
from fake_squad import PipelineBase
from omi_squad.pipeline.use_cases.run import run
from omi_squad.shared.adapters.run_state import RunState


class DroppedTestsGate(PipelineBase):
    def test_tests_refusal_fix_round_then_merges(self):
        # Catches: the fake answering the tests default while the test scripted a drop (so the refusal never
        # appears) or answering the scripted constant after the fix round (so the task never merges); and the
        # gate-fail round for a dropped-tests refusal not being sent as a message or not counted.
        seen = {}

        def agent(slot, argv, cwd):
            if "gate-fail-1.md" in " ".join(argv):
                seen["text"] = (self.fake.runs("OMI-2") / "gate-fail-1.md").read_text(encoding="utf-8")
                seen["summary"] = (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8")
            return self.fake.agent_writes({"a.go": "package a // done\n"})(slot, argv, cwd)

        self.fake.agent = agent
        drop = {"ok": True, "removed": 5, "added": 0, "files": [{"path": "a_test.go", "removed": 5, "added": 0}]}
        self.fake.tests_plan = [drop, {"ok": True, "removed": 0, "added": 0, "files": []}]
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertTrue(seen["text"].startswith(
            "The gate refused the change: it removes 5 test definitions and adds 0."), seen["text"])
        self.assertIn("- a_test.go: -5 +0", seen["text"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)
        self.assertIn("gate-fail-1.md", " ".join(self.fake.harness_argvs()[-1]))
        self.assertIn("tests: FAIL -5 +0, asserts -0 +0, duplicates 0", seen["summary"])
        self.assertIn("tests: ok -0 +0, asserts -0 +0, duplicates 0", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        # The merge re-ran but nothing changed since the gate: gated_sha is that gate's sha, so no second
        # sweep of the scripted answers happened (each scripted drop was popped exactly once, by the gates).
        self.assertEqual(self.fake.tests_plan, [])

    def test_assertion_loss_fix_round_then_merges(self):
        # Catches: a lost assertion (definition count held) passing the gate, or the refusal not counted as a round.
        seen = {}

        def agent(slot, argv, cwd):
            if "gate-fail-1.md" in " ".join(argv):
                seen["text"] = (self.fake.runs("OMI-2") / "gate-fail-1.md").read_text(encoding="utf-8")
                seen["summary"] = (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8")
            return self.fake.agent_writes({"a.go": "package a // done\n"})(slot, argv, cwd)

        self.fake.agent = agent
        loss = {"ok": True, "removed": 1, "added": 1, "asserts_removed": 3, "asserts_added": 1,
                "duplicates": [], "files": [{"path": "tests/test_a.py", "removed": 1, "added": 1,
                                             "asserts_removed": 3, "asserts_added": 1}]}
        clean = {"ok": True, "removed": 0, "added": 0, "asserts_removed": 0, "asserts_added": 0,
                 "duplicates": [], "files": []}
        self.fake.tests_plan = [loss, clean]
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertIn("It removes 3 assertion lines and adds 1.", seen["text"])
        self.assertIn("- tests/test_a.py: -3 +1", seen["text"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)
        self.assertIn("tests: FAIL -1 +1, asserts -3 +1, duplicates 0", seen["summary"])
        self.assertIn("tests: ok -0 +0, asserts -0 +0, duplicates 0",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(self.fake.tests_plan, [])
