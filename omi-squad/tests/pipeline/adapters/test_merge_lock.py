"""Merge locks (pipeline/adapters/merge_lock): named, exclusive, non-blocking OS locks under .omi/squad/."""
import helpers  # noqa: F401
import tempfile
import unittest
from unittest import mock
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

    def test_lock_live_retries_while_probed(self):
        # Catches: a `status` probe holding the lock for an instant leaving the holder with no live lock.
        results = iter([(None, False), ("h", True)])
        with mock.patch.object(self.locks, "lock", side_effect=lambda name: next(results)), \
                mock.patch("omi_squad.pipeline.adapters.merge_lock.time.sleep") as sleep:
            self.assertEqual(self.locks.lock_live("live-OMI-2"), "h")
        self.assertEqual(sleep.call_count, 1)

    def test_lock_live_gives_up_after_all_tries(self):
        other, _ = MergeLock(self.sq).lock("live-OMI-2")
        with mock.patch("omi_squad.pipeline.adapters.merge_lock.time.sleep") as sleep:
            self.assertIsNone(self.locks.lock_live("live-OMI-2"))
        self.assertEqual(sleep.call_count, 4)
        MergeLock(self.sq).unlock(other)

    def test_lock_live_starts_the_sign_when_it_gets_the_lock(self):
        # Catches: the holder of `live-<key>` never signing, so its card looks stopped while it works.
        signs = mock.Mock()
        locks = MergeLock(self.sq, signs=signs)
        handle = locks.lock_live("live-OMI-2")
        self.assertIsNotNone(handle)
        signs.start.assert_called_once_with("OMI-2")
        locks.unlock(handle)

    def test_lock_live_signs_nothing_when_the_lock_is_taken(self):
        # Catches: a refused command signing (and later clearing) a sign it does not own.
        signs = mock.Mock()
        other, _ = MergeLock(self.sq).lock("live-OMI-2")
        with mock.patch("omi_squad.pipeline.adapters.merge_lock.time.sleep"):
            self.assertIsNone(MergeLock(self.sq, signs=signs).lock_live("live-OMI-2"))
        signs.start.assert_not_called()
        MergeLock(self.sq).unlock(other)

    def test_unlock_stops_the_sign_before_the_lock_is_free(self):
        # Catches: the lock freed first, so the next holder's sign starts and is then cleared by this unlock.
        signs = mock.Mock()
        locks = MergeLock(self.sq, signs=signs)
        handle = locks.lock_live("live-OMI-2")
        held_at_stop = []

        def stop(key):
            probe, taken = MergeLock(self.sq).lock("live-OMI-2")
            held_at_stop.append(taken)   # False while this unlock still holds the lock
            if taken:
                MergeLock(self.sq).unlock(probe)

        signs.stop.side_effect = stop
        locks.unlock(handle)
        self.assertEqual(held_at_stop, [False])
        signs.stop.assert_called_once_with("OMI-2")
        again, taken = MergeLock(self.sq).lock("live-OMI-2")
        self.assertTrue(taken)
        MergeLock(self.sq).unlock(again)

    def test_plain_lock_held_and_unlock_none_never_touch_the_signs(self):
        # Catches: a plain lock (merge, owner-<key>, a `status` probe) signing or clearing.
        signs = mock.Mock()
        locks = MergeLock(self.sq, signs=signs)
        handle, taken = locks.lock()
        self.assertTrue(taken)
        self.assertFalse(locks.held("live-OMI-2"))
        self.assertTrue(locks.held("merge"))
        locks.unlock(None)
        locks.unlock(handle)
        signs.start.assert_not_called()
        signs.stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
