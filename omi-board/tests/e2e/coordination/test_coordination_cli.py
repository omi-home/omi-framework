"""File locks and the merge queue. Fixture plan: OMI-1 feature, OMI-2 Alpha (a.py, b.py), OMI-3 Beta (b.py), OMI-4 Gamma (c.py)."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPT, make_root, run_cli, run_cli_json

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "plan.md"


class Coordination(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        plan = self.root / "plan.md"
        shutil.copy(FIXTURE, plan)
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")

    def tearDown(self):
        self._tmp.cleanup()

    def test_lock_all_or_nothing(self):                 # Review Focus 3
        run_cli(self.root, "lock", "OMI-2")             # Alpha: a.py, b.py
        run_cli(self.root, "lock", "OMI-4")             # Gamma: c.py, no overlap
        code, _, err = run_cli(self.root, "lock", "OMI-3")   # Beta: b.py
        self.assertEqual(code, 1); self.assertIn("b.py (OMI-2)", err)
        self.assertEqual({l["path"] for l in run_cli_json(self.root, "locks")}, {"a.py", "b.py", "c.py"})
        self.assertEqual(run_cli(self.root, "lock", "OMI-2")[0], 0)      # already held by itself: fine
        run_cli(self.root, "unlock", "OMI-2")
        self.assertEqual(run_cli(self.root, "lock", "OMI-3")[0], 0)
        self.assertEqual({(l["path"], l["key"]) for l in run_cli_json(self.root, "locks")}, {("b.py", "OMI-3"), ("c.py", "OMI-4")})

    def test_same_path_in_another_repo_is_free(self):
        run_cli(self.root, "edit", "OMI-3", "--repo", "web")
        run_cli(self.root, "lock", "OMI-2")
        self.assertEqual(run_cli(self.root, "lock", "OMI-3")[0], 0)

    def test_queue_order_and_requeue(self):
        for k in ("OMI-2", "OMI-3", "OMI-4"): run_cli(self.root, "queue", "add", k)
        self.assertEqual(run_cli(self.root, "queue", "add", "OMI-2")[0], 1)    # already queued
        self.assertEqual(run_cli_json(self.root, "queue", "next")["key"], "OMI-2")
        self.assertEqual(run_cli(self.root, "queue", "next")[0], 1)      # one merging at a time
        run_cli(self.root, "queue", "requeue", "OMI-2")
        self.assertEqual([q["key"] for q in run_cli_json(self.root, "queue", "list")], ["OMI-3", "OMI-4", "OMI-2"])
        self.assertEqual(run_cli_json(self.root, "queue", "next")["key"], "OMI-3")
        run_cli(self.root, "queue", "done", "OMI-3")
        self.assertEqual([(q["position"], q["key"], q["state"]) for q in run_cli_json(self.root, "queue", "list")],
                         [(1, "OMI-4", "queued"), (2, "OMI-2", "queued")])
        code, _, err = run_cli(self.root, "queue", "next"); run_cli(self.root, "queue", "done", "OMI-4")
        run_cli(self.root, "queue", "next"); run_cli(self.root, "queue", "done", "OMI-2")
        code, _, err = run_cli(self.root, "queue", "next")
        self.assertEqual(code, 1); self.assertIn("merge queue empty or busy", err)
        self.assertIn("queue", [e["field"] for e in run_cli_json(self.root, "history", "OMI-2")])

    def test_live_beat_list_clear(self):
        # Catches: a beat (or a clear/list of signs) going missing, or a bad batch half-writing.
        code, out, _ = run_cli(self.root, "live", "beat", "OMI-2=working", "OMI-3=waiting_slot")
        self.assertEqual(code, 0)
        signs = run_cli_json(self.root, "live", "list")
        self.assertEqual({k: v["state"] for k, v in signs.items()}, {"OMI-2": "working", "OMI-3": "waiting_slot"})
        self.assertTrue(all(open_sign["at"] for open_sign in signs.values()))
        code, _, err = run_cli(self.root, "live", "beat", "OMI-2")
        self.assertEqual(code, 1)   # no state after the key
        self.assertIn("live beat needs KEY=STATE[:<done>/<total>], got 'OMI-2'", err)
        code, _, err = run_cli(self.root, "live", "beat")
        self.assertEqual(code, 1)   # no items at all
        self.assertIn("live beat needs KEY=STATE", err)
        code, _, err = run_cli(self.root, "live", "clear")
        self.assertEqual(code, 1)   # no keys to clear
        self.assertIn("live clear needs an item key", err)
        self.assertEqual(run_cli(self.root, "live", "beat", "OMI-2=idle")[0], 1)   # unknown state
        self.assertEqual(run_cli(self.root, "live", "beat", "OMI-9=working")[0], 1)   # unknown item
        signs = run_cli_json(self.root, "live", "list")   # the bad beats changed nothing
        self.assertEqual({k: v["state"] for k, v in signs.items()}, {"OMI-2": "working", "OMI-3": "waiting_slot"})
        code, _, _ = run_cli(self.root, "live", "clear", "OMI-2", "OMI-3")
        self.assertEqual(code, 0)
        self.assertEqual(run_cli_json(self.root, "live", "list"), {})
        self.assertEqual(run_cli(self.root, "live", "clear", "OMI-2")[0], 0)   # no sign to clear: fine

    def test_live_sign_carries_a_count(self):
        # Catches: a beat count missing from `live list`, or a beat without one keeping an old count.
        code, _, _ = run_cli(self.root, "live", "beat", "OMI-2=working:14/36")
        self.assertEqual(code, 0)
        signs = run_cli_json(self.root, "live", "list")
        self.assertEqual((signs["OMI-2"]["state"], signs["OMI-2"]["done"], signs["OMI-2"]["total"]),
                         ("working", 14, 36))
        run_cli(self.root, "live", "beat", "OMI-2=working")
        signs = run_cli_json(self.root, "live", "list")
        self.assertEqual((signs["OMI-2"]["done"], signs["OMI-2"]["total"]), (None, None))

    def test_live_beat_bad_count_writes_nothing(self):
        # Catches: a bad count accepted, its message drifting, or a later bad item leaving the earlier ones written.
        for item in ("OMI-2=working:36/14", "OMI-2=working:x/36", "OMI-2=working:14", "OMI-2=working:-1/36"):
            code, _, err = run_cli(self.root, "live", "beat", item)
            self.assertEqual(code, 1)
            self.assertIn(f"live beat needs KEY=STATE[:<done>/<total>], got '{item}'", err)
        code, _, err = run_cli(self.root, "live", "beat", "OMI-2=working:14/36", "OMI-3=working:1/0")
        self.assertEqual(code, 1)
        self.assertIn("live beat needs KEY=STATE[:<done>/<total>], got 'OMI-3=working:1/0'", err)
        self.assertEqual(run_cli_json(self.root, "live", "list"), {})

    def test_a_group_cannot_be_queued(self):
        run_cli(self.root, "add", "task", "Group")                  # OMI-5
        run_cli(self.root, "add", "task", "Part", "--parent", "OMI-5")  # OMI-6
        code, out, err = run_cli(self.root, "queue", "add", "OMI-5")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("OMI-5 has sub-tasks: it is never merged itself", err)
        self.assertEqual(run_cli_json(self.root, "queue", "list"), [])
        self.assertEqual(run_cli(self.root, "queue", "add", "OMI-6")[0], 0)

    def test_concurrent_lock_one_winner(self):
        # Catches: two dispatches both locking shared.py because each checked before the other wrote.
        tasks = "".join(f"### Task {n}: T{n}\n\n**Files:**\n- Modify: `shared.py`\n\n" for n in range(1, 7))
        plan = self.root / "shared.md"
        plan.write_text(f"# Shared Implementation Plan\n\n{tasks}", encoding="utf-8")
        keys = run_cli_json(self.root, "import-plan", str(plan), "--repo", "sandbox/api")["created"][1:]
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "--root", str(self.root), "lock", key],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for key in keys]
        codes = [p.wait(timeout=60) for p in procs]
        self.assertEqual(sorted(codes), [0, 1, 1, 1, 1, 1])


if __name__ == "__main__":
    unittest.main()
