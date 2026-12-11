"""agent_run with fake ports: a usage-limited first pick fails over to the second; one slot, rows closed."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from fake_ports import FakeBoard, FakeContainers, FakeHarnesses, FakeJobs, FakeSlotLock, FakeState, fake_ports
from omi_squad.agents.use_cases.agent_run import agent_run
from omi_squad.shared.domain.paths import runs_dir
from omi_squad.shared.domain.squad import Squad


class _Adapter:
    NAME = "fake"
    RESUME_ACROSS_ACCOUNTS = False

    def __init__(self, results):
        self.results = list(results)

    def build_cmd(self, *a):
        return ["fresh"]

    def resume_cmd(self, *a):
        return ["resume"]

    def can_resume(self, account):
        return True

    def session_gone(self, stdout, stderr):
        return False

    def files_for(self, role, account, rules, model, effort):
        return {}

    def env_for(self, account, secret, role):
        return {}

    def parse_result(self, stdout):
        return self.results.pop(0)


def _parsed(ok=True, session="s-1", usage_text=None):
    return {"session_id": session, "ok": ok, "input_tokens": 1, "output_tokens": 2, "cache_read_tokens": 0,
            "cache_creation_tokens": 0, "cost_usd": 0.01, "duration_ms": 5, "model": "m",
            "error": None if ok else "limited", "rate_limit_events": [], "usage_limit_text": usage_text,
            "skills": {}}


class AgentRunFakes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")
        (runs_dir(self.sq, "OMI-2")).mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_usage_limit_first_pick_second_runs_row_left_for_collect(self):
        picks = [
            {"profile": "eng-a", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "A"},
            {"profile": "eng-b", "level": "medium", "harness": "fake", "model": "m", "effort": "low", "account": "B"},
        ]
        board = FakeBoard(picks=picks)
        adapter = _Adapter([_parsed(ok=False, session="s-9", usage_text={"resets": "5pm"}), _parsed(ok=True)])
        containers = FakeContainers(results=[
            subprocess.CompletedProcess([], 0, "limited-out", ""),
            subprocess.CompletedProcess([], 0, "", ""),   # git reset on the rerun
            subprocess.CompletedProcess([], 0, "", ""),   # git clean on the rerun
            subprocess.CompletedProcess([], 0, "ok-out", ""),
        ])
        slot_lock = FakeSlotLock()
        ports = fake_ports(board=board, containers=containers, jobs=FakeJobs(), state=FakeState(),
                           harnesses=FakeHarnesses({"fake": adapter}), slot_lock=slot_lock)
        outcome = agent_run(ports, self.sq, "OMI-2", kind="eng", role="engineer", finish=False,
                            fresh=lambda h, m, e: h.build_cmd("", "engineer", m, e))
        self.assertIsNone(outcome)   # the second pick ran to completion
        self.assertEqual(slot_lock.holders, {})   # slot released
        self.assertIn(("call", ("squad-config", "account", "rest", "A", "--until", "2026-12-07T17:00:00Z", "--error", "usage limit: resets 5pm"), None), board.calls)   # A rested
        self.assertEqual([r["outcome"] for r in board.run_rows], ["usage_limit", "running"])
        runs = runs_dir(self.sq, "OMI-2")
        self.assertEqual([p.name for p in runs.glob("run-*.json")], ["run-1.json"])
        limited = json.loads(next(runs.glob("limited-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(limited["stdout"], "limited-out")
        stored = json.loads((runs / "run-1.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["stdout"], "ok-out")
        self.assertEqual(stored["meta"]["account"], "B")


if __name__ == "__main__":
    unittest.main()
