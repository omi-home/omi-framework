"""A refusal by omi-lint through the whole pipeline: the engineer's gate-fail round, then the task merges."""
import json

from fake_ports import lint_payload, violation
from fake_squad import PipelineBase
from omi_squad.pipeline.use_cases.run import run
from omi_squad.shared.adapters.run_state import RunState

TWO_TESTS = "def test_a():\n    assert 1 == 1\n\n\ndef test_b():\n    assert 2 == 2\n"
ONE_TEST = "def test_a():\n    assert 1 == 1\n"


class DroppedTestsGate(PipelineBase):
    def _run(self, first, then):
        """OMI-2 run with an engineer that writes `first`, then `then` once it got gate-fail-1.md. Returns what the
        engineer read in that round."""
        seen = {}

        def agent(slot, argv, cwd):
            files = first
            if "gate-fail-1.md" in " ".join(argv):
                files = then
                for name in ("gate-fail-1.md", "summary.md"):
                    seen[name] = (self.fake.runs("OMI-2") / name).read_text(encoding="utf-8")
            return self.fake.agent_writes(files)(slot, argv, cwd)

        self.fake.agent = agent
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")], (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)
        return seen

    def test_lost_tests_fix_round_then_merges(self):
        # Catches: the refusal not sent to the engineer as a message, not counted, or answered again after the
        # fix round so the task never merges.
        self.fake.lint_plan = [lint_payload(violation("lost-tests", "a_test.go", "loses 5 test definitions (-5 +0)")),
                               lint_payload()]
        seen = self._run({"a.go": "package a // done\n"}, {"a.go": "package a // done\n"})
        self.assertIn("- a_test.go: [lost-tests] loses 5 test definitions (-5 +0)", seen["gate-fail-1.md"])
        self.assertIn("lint: FAIL 1\na_test.go: [lost-tests] loses 5", seen["summary.md"])
        self.assertIn("lint: ok", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(self.fake.lint_plan, [])

    def test_real_omi_lint_refuses_a_deleted_test_until_it_is_back(self):
        # Catches: lint.json, the command line or the JSON of this checkout's omi-lint not fitting the gate.
        self.fake.lint_plan = None
        path = self.sq.root / ".omi" / "omi-setting.json"
        setting = json.loads(path.read_text(encoding="utf-8"))
        setting["skills"]["mode"] = "warn"   # the fixture's flat Go files break the layout rule of the tree
        path.write_text(json.dumps(setting), encoding="utf-8")
        self.fake.push_to_develop({"tests/test_a.py": TWO_TESTS})
        self.board.call("edit", "OMI-2", "--file", "create:a.go", "--file", "modify:tests/test_a.py")
        seen = self._run({"a.go": "package a // done\n", "tests/test_a.py": ONE_TEST}, {"tests/test_a.py": TWO_TESTS})
        self.assertIn("- tests/test_a.py: [lost-tests] loses 1 test definitions (-1 +0)", seen["gate-fail-1.md"])
        self.assertIn("lint: ok\narchitecture: off\n",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
