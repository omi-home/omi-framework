"""Run state: per-item state.json under runs/<KEY>/, defaults merged under the saved dict."""
import json
import tempfile
import unittest
from pathlib import Path, PurePath

from omi_squad.shared.adapters.run_state import EMPTY_STATE, RunState
from omi_squad.shared.domain.squad import Squad


class RunStateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1,
                        max_attempts=3, gate_slots=1, profiles={}, apps=[], label="x")
        self.state = RunState(self.sq)

    def tearDown(self):
        self._tmp.cleanup()

    def test_load_defaults_when_no_file(self):
        self.assertEqual(self.state.load("OMI-2"), {**EMPTY_STATE, "recorded": [], "nits_recorded": []})
        # Catches: the mutable defaults shared between loads, so one item's nits leak into the next load.
        first = self.state.load("OMI-2")
        first["nits_recorded"].append("a.go:L1: nit: x")
        first["recorded"].append("run-1.json")
        self.assertEqual(self.state.load("OMI-2")["nits_recorded"], [])
        self.assertEqual(self.state.load("OMI-2")["recorded"], [])

    def test_save_then_load_round_trip(self):
        # Catches: state written by one process (attempts, sessions, merge_result) lost by the next.
        state = self.state.load("OMI-2")
        state["attempts"] = 2
        state["engineer_session"] = "s-1"
        state["recorded"] = ["run-1.json"]
        state["merge_result"] = {"kind": "merged", "detail": "abc"}
        self.state.save("OMI-2", state)
        self.assertEqual(self.state.load("OMI-2"), state)

    def test_load_merges_defaults_under_saved(self):
        folder = Path(self._tmp.name) / ".omi" / "squad" / "runs" / "OMI-2"
        folder.mkdir(parents=True)
        (folder / "state.json").write_text(json.dumps({"attempts": 5}), encoding="utf-8")
        loaded = self.state.load("OMI-2")
        self.assertEqual(loaded["attempts"], 5)
        self.assertEqual(loaded["recorded"], [])
        self.assertEqual(loaded["nits_recorded"], [])
        self.assertIsNone(loaded["engineer_session"])

    def test_save_creates_folder_and_leaves_no_tmp(self):
        # Catches: a crash mid-write leaving a torn state.json (the tmp + replace must be atomic).
        self.state.save("OMI-2", self.state.load("OMI-2"))
        folder = Path(self._tmp.name) / ".omi" / "squad" / "runs" / "OMI-2"
        self.assertTrue((folder / "state.json").is_file())
        self.assertFalse((folder / "state.json.tmp").exists())

    def test_accepts_a_pure_path_root(self):
        # Catches: state file I/O failing when Squad.root is a PurePath (no exists/read_text there).
        sq = Squad(root=PurePath(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                   gate_slots=1, profiles={}, apps=[], label="x")
        state = RunState(sq)
        saved = state.load("OMI-3")
        saved["attempts"] = 4
        state.save("OMI-3", saved)
        self.assertEqual(state.load("OMI-3")["attempts"], 4)


if __name__ == "__main__":
    unittest.main()
