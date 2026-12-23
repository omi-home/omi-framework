"""OS locks (shared/adapters/os_lock): exclusive, non-blocking, freed by unlock or by the holder's death."""
import helpers  # noqa: F401
import tempfile
import unittest
from pathlib import Path

from omi_squad.shared.adapters import os_lock


class OsLockTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "a" / "x.live"

    def tearDown(self):
        self._tmp.cleanup()

    def test_second_lock_is_refused_until_unlock(self):
        # Catches: two holders of one lock, or a released lock that cannot be taken again.
        handle = os_lock.try_lock(self.path)
        self.assertIsNotNone(handle)
        self.assertIsNone(os_lock.try_lock(self.path))
        os_lock.unlock(handle)
        again = os_lock.try_lock(self.path)
        self.assertIsNotNone(again)
        os_lock.unlock(again)

    def test_unlock_of_none_is_a_no_op(self):
        os_lock.unlock(None)


if __name__ == "__main__":
    unittest.main()
