"""The status use case (workspace/use_cases/status) and the status text: items, costs, Docker, kept work."""
import dataclasses
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_squad import FakeSquad
from helpers import run_cli
from omi_squad.entry import wiring
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain.errors import InfraError
from omi_squad.workspace.domain.status_text import status_text
from omi_squad.workspace.use_cases.status import status


class DaemonOff:
    def ensure_daemon(self):
        raise InfraError("docker daemon is not running")

    def resources(self):
        raise AssertionError("resources asked with the daemon off")


class Status(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def status(self, containers=None):
        p = wiring.workspace_ports(self.fake.sq, self.fake.board)
        return status(dataclasses.replace(p, containers=containers) if containers else p, self.fake.sq)

    def test_status_totals(self):
        board, sq = self.fake.board, self.fake.sq
        board.agent_run("OMI-2", slot="eng-1", input_tokens=10, output_tokens=5, cost=0.5)
        board.agent_run("OMI-2", slot="eng-1", input_tokens=1, output_tokens=1, cost=0.25)
        board.agent_run("OMI-3", slot="eng-2", input_tokens=100, output_tokens=50, cost=1.0)
        data = self.status(DaemonOff())
        items = {i["key"]: i for i in data["items"]}
        self.assertEqual(sorted(items), ["OMI-2", "OMI-3"])
        self.assertEqual((items["OMI-2"]["cost_usd"], items["OMI-2"]["input_tokens"]), (0.75, 11))
        self.assertEqual(items["OMI-2"]["attempts"], 0)
        self.assertEqual(data["totals"]["cost_usd"], 1.75)
        self.assertIsNone(data["docker"])
        self.assertEqual(data["kept"], [])

    def test_status_counts_unpriced_runs(self):
        # Catches: a finished run with no price (HuyIDE/OpenCode null cost) vanishing from the totals
        # instead of counting as unpriced per item and in total; a still-running run must not count.
        board, sq = self.fake.board, self.fake.sq
        board.agent_run("OMI-2", slot="eng-1", input_tokens=10, output_tokens=5, cost=0.5, outcome="ok")
        board.agent_run("OMI-2", slot="eng-1", input_tokens=1, output_tokens=1, outcome="ok")
        board.agent_run("OMI-2", slot="eng-1", input_tokens=2, output_tokens=2, outcome="error")
        board.agent_run("OMI-2", slot="eng-1", outcome="running")
        board.agent_run("OMI-3", slot="eng-2", input_tokens=100, output_tokens=50, cost=1.0, outcome="ok")
        data = self.status(DaemonOff())
        items = {i["key"]: i for i in data["items"]}
        self.assertEqual(items["OMI-2"]["unpriced"], 2)
        self.assertEqual(items["OMI-3"]["unpriced"], 0)
        self.assertEqual(data["totals"]["unpriced"], 2)

    def test_status_counts_only_task_kinds(self):
        # Catches: epic, nfr and change items with a stage counted as tasks (not the one list pipeline uses).
        board, sq = self.fake.board, self.fake.sq
        task = board.call("add", "task", "T", "--repo", "sandbox/api")["key"]
        board.move_stage(task, "running")
        others = []
        for kind in ("epic", "nfr", "change"):
            key = board.call("add", kind, kind.title(), "--repo", "sandbox/api")["key"]
            board.move_stage(key, "running")
            others.append(key)
        data = self.status(DaemonOff())
        keys = {i["key"] for i in data["items"]}
        self.assertIn(task, keys)
        self.assertFalse(keys & set(others), keys)

    def test_status_adds_up_skills_per_item(self):
        # Catches: skills summed outside status (a second agent-run list, spliced by line index: F-23).
        board, sq = self.fake.board, self.fake.sq
        board.agent_run("OMI-2", slot="eng-1", skills=json.dumps({"omi-skills:execute": 1}))
        board.agent_run("OMI-2", slot="eng-1", skills=json.dumps({"omi-skills:execute": 2, "omi-skills:debug": 1}))
        board.agent_run("OMI-3", slot="eng-2")
        data = self.status(DaemonOff())
        items = {i["key"]: i for i in data["items"]}
        self.assertEqual(items["OMI-2"]["skills"], {"omi-skills:execute": 3, "omi-skills:debug": 1})
        self.assertEqual(items["OMI-3"]["skills"], {})
        lines = status_text(data).splitlines()
        self.assertRegex(next(x for x in lines if x.startswith("OMI-2")), r"skills execute×3 debug×1$")
        self.assertNotIn("skills", next(x for x in lines if x.startswith("OMI-3")))

    def test_status_text_aligns_waiting_rows(self):
        # Catches: a waiting (needs_decision) stage pushing its row's assignee column right of the others (F-24).
        row = dict(status="open", assignee="eng-1", attempts=1, input_tokens=1, output_tokens=1, cost_usd=0, skills={})
        data = {"items": [dict(row, key="OMI-2", stage="waiting", last_stop="needs_decision"),
                          dict(row, key="OMI-3", stage="running", last_stop=None)],
                "totals": dict(runs=0, input_tokens=0, output_tokens=0, cache_read_tokens=0, cost_usd=0),
                "docker": None, "kept": [], "orphaned": []}
        lines = status_text(data).splitlines()
        self.assertEqual(lines[0].index("eng-1"), lines[1].index("eng-1"))

    def _orphans(self, stage, fixes=(), held=False):
        from omi_squad.pipeline.adapters.merge_lock import MergeLock
        from omi_squad.shared.adapters.run_files import RunFiles
        board, sq = self.fake.board, self.fake.sq
        board.move_stage("OMI-2", stage)
        for name in fixes:
            RunFiles(sq).write("OMI-2", name, "fix\n")
        handle = MergeLock(sq).lock("live-OMI-2")[0] if held else None
        try:
            return [o for o in self.status(DaemonOff())["orphaned"] if o["key"] == "OMI-2"]
        finally:
            MergeLock(sq).unlock(handle)

    def test_fixing_without_live_lock_is_orphaned(self):
        # Catches: an item left at fixing with no live command going unflagged, or resume naming fix-1 not the newest.
        self.assertEqual(self._orphans("fixing", ["fix-1.md", "fix-2.md"]),
                         [{"key": "OMI-2", "stage": "fixing",
                           "resume": "omi_squad.py fix OMI-2 .omi/squad/runs/OMI-2/fix-2.md"}])

    def test_held_live_lock_is_not_orphaned(self):
        self.assertEqual(self._orphans("running", held=True), [])

    def test_waiting_is_never_orphaned(self):
        self.assertEqual(self._orphans("waiting"), [])

    def test_gate_stage_resume_is_gate(self):
        self.assertEqual(self._orphans("gate", ["fix-1.md"])[0]["resume"], "omi_squad.py gate OMI-2")

    def test_orphaned_qc_chore_resumes_with_quality_control(self):
        # Catches: an orphaned quality-control chore told to `gate` (it has no branch to gate).
        board = self.fake.board
        key = board.call("add", "chore", "Quality control before release of omi-framework",
                         "--repo", "omi-framework", "--level", "high")["key"]
        board.call("label", key, "quality-control")
        board.move_stage(key, "review")
        orphan = [o for o in self.status(DaemonOff())["orphaned"] if o["key"] == key]
        self.assertEqual(orphan, [{"key": key, "stage": "review",
                                   "resume": "omi_squad.py quality-control omi-framework"}])

    def test_kept_blocked_branch(self):
        board, sq = self.fake.board, self.fake.sq
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n"}, status="BLOCKED", question="no db")
        from omi_squad.agents.use_cases.dispatch import dispatch
        from omi_squad.entry import wiring
        dispatch(wiring.agents_ports(sq, board), sq, "OMI-2", "engineer", None, None)
        with mock.patch.object(DockerContainers, "resources", return_value={"containers": 4, "volumes": 2, "image_bytes": 9}):
            data = self.status()
        self.assertEqual(data["kept"], [{"key": "OMI-2", "reason": "blocked: branch task/OMI-2 and its session kept"}])
        self.assertEqual(data["docker"], {"containers": 4, "volumes": 2, "image_bytes": 9})
        code, out, err = run_cli(sq.root, "status")
        self.assertEqual(code, 0, err)
        self.assertIn("OMI-2", out)
        self.assertIn("total", out)


if __name__ == "__main__":
    unittest.main()
