"""Merge locks (pipeline/adapters/merge_lock): named, exclusive, non-blocking OS locks under .omi/squad/."""
import helpers  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from omi_squad.pipeline.adapters.merge_lock import MergeLock


class MergeLockTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = SimpleNamespace(root=Path(self._tmp.name))   # the lock reads only the workspace root
        self.locks = MergeLock(self.sq)

    def tearDown(self):
        self._tmp.cleanup()

    def test_second_holder_is_refused_until_the_first_unlocks(self):
        # Catches: two live drainers merging at once, or a released lock that cannot be taken again.
        handle, taken = self.locks.lock()
        self.assertTrue(taken)
        self.assertTrue((self.sq.root / ".omi" / "squad" / "merge.lock").exists())
        self.assertEqual(MergeLock(self.sq).lock(), (None, False))
        self.locks.unlock(handle)
        again, taken = MergeLock(self.sq).lock()
        self.assertTrue(taken)
        self.locks.unlock(again)

    def test_names_lock_independently(self):
        # Catches: an owner lock (`owner-<key>`) blocking the merge lock, or one key's owner lock another's.
        merge, _ = self.locks.lock()
        owner, taken = self.locks.lock("owner-OMI-2")
        self.assertTrue(taken)
        other, taken = self.locks.lock("owner-OMI-3")
        self.assertTrue(taken)
        self.assertEqual(self.locks.lock("owner-OMI-2"), (None, False))
        for handle in (merge, owner, other):
            self.locks.unlock(handle)

    def test_unlock_of_an_untaken_lock_is_a_no_op(self):
        # Catches: `_merge` failing in its finally when it never got its owner lock (handle None).
        self.locks.unlock(None)


if __name__ == "__main__":
    unittest.main()
