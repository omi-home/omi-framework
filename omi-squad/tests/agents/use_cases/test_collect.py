"""Collect with fake ports: no run file is infra; a recorded run is read once (idempotent)."""
import json
import tempfile
import unittest
from pathlib import Path

from fake_ports import FakeBoard, FakeState, fake_ports
from omi_squad.agents.use_cases.collect import collect
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.domain.paths import runs_dir
from omi_squad.shared.domain.squad import Squad


class CollectFakes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")
        self.board = FakeBoard()

    def tearDown(self):
        self._tmp.cleanup()

    def _run_file(self, session="s-1", ok_stdout=None):
        runs = runs_dir(self.sq, "OMI-2")
        runs.mkdir(parents=True, exist_ok=True)
        meta = {"profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        data = {"type": "result", "subtype": "success", "is_error": False, "session_id": session,
                "total_cost_usd": 0.01, "duration_ms": 5, "num_turns": 1,
                "usage": {"input_tokens": 1, "output_tokens": 2}}
        (runs / "run-1.json").write_text(json.dumps({"meta": meta, "stdout": json.dumps(data)}), encoding="utf-8")
        (runs / "report.md").write_text("Status: DONE\nRulings: none\n", encoding="utf-8")

    def test_collect_without_run_is_infra(self):
        ports = fake_ports(board=self.board, state=FakeState())
        outcome = collect(ports, self.sq, "OMI-2")
        self.assertEqual(outcome.kind, "infra")

    def test_collect_records_once_and_reads_report(self):
        self._run_file()
        state = FakeState()
        ports = fake_ports(board=self.board, state=state)
        outcome = collect(ports, self.sq, "OMI-2")
        self.assertEqual(outcome.kind, "ok")
        self.assertEqual(state.load("OMI-2")["engineer_session"], "s-1")
        self.assertEqual(len([c for c in self.board.calls if c[0] == "agent_run"]), 1)
        again = collect(ports, self.sq, "OMI-2")
        self.assertEqual(again.kind, "ok")
        self.assertEqual(len([c for c in self.board.calls if c[0] == "agent_run"]), 1)


if __name__ == "__main__":
    unittest.main()
