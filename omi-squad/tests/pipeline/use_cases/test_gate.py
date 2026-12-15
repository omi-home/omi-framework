"""gate: each app's verify runs only when it covers one of the task's files; omi-check always runs."""
import dataclasses
import unittest
from pathlib import PurePosixPath
from types import SimpleNamespace

from fake_ports import FakeBoard, FakeFiles, FakeJobs, pipeline_fake_ports
from fake_squad import PipelineBase
from omi_squad.agents.use_cases.dispatch import dispatch
from omi_squad.entry import wiring
from omi_squad.pipeline.use_cases.gate import gate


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

    def test_gate_with_no_matching_command_still_runs_omi_check(self):
        sq, cmds = self._run([{"run": "echo test-web", "paths": ["web"]}])
        self.assertEqual(len(cmds), 1)
        self.assertIn("omi-check", cmds[0])


class GateRefusesDroppedTests(unittest.TestCase):
    def _gate(self, body):
        # Catches: a branch deleting tests passing the gate because the remaining suite is green (OMI-330).
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": body,
                                "files": [{"path": "a.go"}]})
        counts = {"ok": True, "removed": 5, "added": 0,
                  "files": [{"path": "a_test.go", "removed": 5, "added": 0}]}
        jobs = FakeJobs(job_results=[{"ok": True}, counts, {"ok": True, "exit": 0, "tail": ""}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents),
                                    repos=SimpleNamespace(repo_of=lambda path: "sandbox/api"))
        ok, text, outside = gate(ports, sq, "OMI-2")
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

    def _gate_counts(self, body, counts):
        # Catches: a duplicate or assertion loss passing the gate, or the marker not exempting them.
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "body": body,
                                "files": [{"path": "a.go"}]})
        jobs = FakeJobs(job_results=[{"ok": True}, counts, {"ok": True, "exit": 0, "tail": ""}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop", apps=[])
        ports = dataclasses.replace(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents),
                                    repos=SimpleNamespace(repo_of=lambda path: "sandbox/api"))
        ok, text, outside = gate(ports, sq, "OMI-2")
        return ok, text, outside, jobs, runs

    def test_duplicate_refuses_with_new_summary(self):
        # Catches: a copied test failing the gate silently, or the summary not naming asserts/duplicates.
        counts = {"ok": True, "removed": 0, "added": 1, "asserts_removed": 0, "asserts_added": 2,
                  "duplicates": [{"path": "tests/test_a.py", "test": "test_b", "copy_of": "test_a"}],
                  "files": [{"path": "tests/test_a.py", "removed": 0, "added": 1,
                             "asserts_removed": 0, "asserts_added": 2}]}
        ok, text, outside, jobs, runs = self._gate_counts("build it", counts)
        self.assertFalse(ok)
        self.assertIn("- tests/test_a.py: test_b duplicates test_a", text)
        self.assertFalse(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("tests: FAIL -0 +1, asserts -0 +2, duplicates 1", runs.read("OMI-2", "summary.md"))

    def test_duplicate_with_marker_passes(self):
        counts = {"ok": True, "removed": 0, "added": 1, "asserts_removed": 0, "asserts_added": 2,
                  "duplicates": [{"path": "tests/test_a.py", "test": "test_b", "copy_of": "test_a"}],
                  "files": [{"path": "tests/test_a.py", "removed": 0, "added": 1,
                             "asserts_removed": 0, "asserts_added": 2}]}
        ok, _, _, jobs, runs = self._gate_counts("build it\n\n**Tests:** may drop (feature removed)", counts)
        self.assertTrue(ok)
        self.assertTrue(any("verify" in call[2] for call in jobs.job_calls))
        self.assertIn("tests: ok -0 +1, asserts -0 +2, duplicates 1", runs.read("OMI-2", "summary.md"))

    def test_assertion_loss_refuses(self):
        # Catches: an assertion dropped behind an equal definition count passing the gate.
        counts = {"ok": True, "removed": 1, "added": 1, "asserts_removed": 3, "asserts_added": 1,
                  "duplicates": [],
                  "files": [{"path": "tests/test_a.py", "removed": 1, "added": 1,
                             "asserts_removed": 3, "asserts_added": 1}]}
        ok, text, _, _, runs = self._gate_counts("build it", counts)
        self.assertFalse(ok)
        self.assertIn("It removes 3 assertion lines and adds 1.", text)
        self.assertIn("tests: FAIL -1 +1, asserts -3 +1, duplicates 0", runs.read("OMI-2", "summary.md"))


class GateSummaryInMemory(unittest.TestCase):
    def test_gate_result_appended_to_summary_through_runs(self):
        # Catches: the gate's result written anywhere but runs/<KEY>/summary.md, or replacing what is there.
        runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "files": [{"path": "a.go"}]})
        jobs = FakeJobs(job_results=[{"ok": False, "outside": ["b.go"]}])
        agents = SimpleNamespace(claim=lambda kind, key: "gate-1", release=lambda slot: None)
        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123", base_branch="develop")
        ok, _, outside = gate(pipeline_fake_ports(board=board, jobs=jobs, runs=runs, agents=agents), sq, "OMI-2")
        self.assertEqual((ok, outside), (False, ["b.go"]))
        self.assertEqual(runs.read("OMI-2", "summary.md"), "# OMI-2 summary\n\n## Gate\n\nscope: FAIL b.go\n")


if __name__ == "__main__":
    unittest.main()
