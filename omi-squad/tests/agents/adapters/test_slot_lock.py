"""Slot locks (agents/adapters/slot_lock): a slot is held by a live process's OS lock, so it dies with it."""
import helpers  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from helpers import SCRIPTS
from omi_squad.agents.adapters.slot_lock import SlotLock

HOLD = """
import sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from types import SimpleNamespace
from omi_squad.agents.adapters.slot_lock import SlotLock
ok = SlotLock(SimpleNamespace(root=Path(sys.argv[2]))).try_claim("eng-1", "OMI-2")
print("claimed" if ok else "refused", flush=True)
time.sleep(60)
"""


class SlotLockTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)   # runs last: after a holder's kill and wait
        self.root = Path(self._tmp.name)
        self.sq = SimpleNamespace(root=self.root)   # the lock reads only the workspace root
        self.lock_file = self.root / ".omi" / "squad" / "slots" / "eng-1.lock"

    def tearDown(self):
        SlotLock(self.sq).release("eng-1")

    def holder(self):
        proc = subprocess.Popen([sys.executable, "-c", HOLD, str(SCRIPTS), str(self.root)],
                                stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.addCleanup(proc.stdout.close)
        self.assertEqual(proc.stdout.readline().strip(), "claimed")
        return proc

    def test_killed_holder_frees_the_slot(self):
        # Catches: a killed command's slot staying held while its item's stage is active.
        proc = self.holder()
        self.assertFalse(SlotLock(self.sq).try_claim("eng-1", "OMI-3"))
        self.assertEqual(self.lock_file.read_text(encoding="utf-8"), "OMI-2")
        proc.kill()
        proc.wait()
        self.assertTrue(SlotLock(self.sq).try_claim("eng-1", "OMI-3"))
        self.assertEqual(self.lock_file.read_text(encoding="utf-8"), "OMI-3")

    def test_lock_file_without_live_holder_is_taken_over(self):
        self.lock_file.parent.mkdir(parents=True)
        self.lock_file.write_text("OMI-9", encoding="utf-8")
        self.assertTrue(SlotLock(self.sq).try_claim("eng-1", "OMI-3"))
        self.assertEqual(self.lock_file.read_text(encoding="utf-8"), "OMI-3")

    def test_release_through_another_instance_frees_the_slot(self):
        # Catches: the held handle living on the instance, while wiring builds a fresh SlotLock per call.
        self.assertTrue(SlotLock(self.sq).try_claim("eng-1", "OMI-3"))
        self.assertFalse(SlotLock(self.sq).try_claim("eng-1", "OMI-4"))
        SlotLock(self.sq).release("eng-1")
        self.assertFalse(self.lock_file.exists())
        self.assertTrue(SlotLock(self.sq).try_claim("eng-1", "OMI-4"))

    def test_failing_write_leaves_the_slot_claimable(self):
        # Catches: the OS lock kept by a claim that raised, so nobody releases it while the process lives.
        with mock.patch.object(Path, "write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                SlotLock(self.sq).try_claim("eng-1", "OMI-3")
        self.assertTrue(SlotLock(self.sq).try_claim("eng-1", "OMI-4"))

    def test_failing_unlink_still_frees_the_os_lock(self):
        # Catches: a sharing error on the lock file leaving the slot held by this process.
        self.assertTrue(SlotLock(self.sq).try_claim("eng-1", "OMI-3"))
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("in use")):
            with self.assertRaises(PermissionError):
                SlotLock(self.sq).release("eng-1")
        self.assertTrue(SlotLock(self.sq).try_claim("eng-1", "OMI-4"))


if __name__ == "__main__":
    unittest.main()
