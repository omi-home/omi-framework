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
