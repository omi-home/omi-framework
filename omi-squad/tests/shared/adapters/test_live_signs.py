"""LiveSigns (shared/adapters/live_signs): signs of life on one thread, dropped on failure, cleared on stop."""
import helpers  # noqa: F401  puts scripts/ on sys.path, so a test file run alone imports omi_squad
import threading
import time
import unittest

from omi_squad.shared.adapters.live_signs import LiveSigns


class FakeBoard:
    """Records beats and clears; `slow` blocks the beat on an event, `fail` makes every call raise."""

    def __init__(self, fail=False, slow=False):
        self.lock = threading.Lock()
        self.beats = []      # list of dict copies
        self.clears = []     # list of keys
        self.fail = fail
        self.slow = slow
        self.started = threading.Event()   # set when a beat begins (slow mode)
        self.release = threading.Event()   # the test releases a slow beat
        if slow:
            self.release.set()

    def live_beat(self, states):
        if self.fail:
            raise RuntimeError("board down")
        if self.slow:
            self.started.set()
            self.release.wait(timeout=10)
        with self.lock:
            self.beats.append(dict(states))

    def live_clear(self, key):
        if self.fail:
            raise RuntimeError("board down")
        with self.lock:
            self.clears.append(key)

    def snapshot(self):
        with self.lock:
            return [dict(b) for b in self.beats], list(self.clears)


def wait_for(predicate, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


class LiveSignsTest(unittest.TestCase):
    def make(self, board=None, interval=0.05):
        board = board or FakeBoard()
        return board, LiveSigns(board, interval=interval)

    def test_first_write_comes_at_once(self):
        # Catches: the sign only after the first interval, so a short command never shows alive.
        board, signs = self.make(interval=30)
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.stop("OMI-1")

    def test_two_started_keys_go_in_one_write(self):
        # Catches: one `live_beat` per key, so the board takes a call per item.
        board, signs = self.make(interval=30)
        signs.start("OMI-1")
        signs.start("OMI-2")
        self.assertTrue(wait_for(lambda: any(b == {"OMI-1": "working", "OMI-2": "working"}
                                             for b in board.snapshot()[0])))
        signs.stop("OMI-1")
        signs.stop("OMI-2")

    def test_writes_repeat_every_interval(self):
        # Catches: the thread writing once and stopping, so the sign goes stale while working.
        board, signs = self.make(interval=0.05)
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: len(board.snapshot()[0]) >= 3, timeout=2))
        signs.stop("OMI-1")

    def test_waiting_is_written_at_once(self):
        # Catches: the slot wait showing only at the next periodic write.
        board, signs = self.make(interval=30)
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.waiting("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:] == [{"OMI-1": "waiting_slot"}]))
        signs.stop("OMI-1")

    def test_unknown_key_is_ignored(self):
        # Catches: `waiting`/`working` starting a sign nobody started here, or raising on it.
        board, signs = self.make(interval=30)
        signs.waiting("OMI-9")
        signs.working("OMI-9")
        time.sleep(0.2)
        self.assertEqual(board.snapshot(), ([], []))
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.waiting("OMI-9")
        signs.working("OMI-9")
        time.sleep(0.2)
        self.assertEqual(board.snapshot()[0], [{"OMI-1": "working"}])
        signs.stop("OMI-1")

    def test_stop_during_a_slow_beat_clears_after_it_and_no_beat_follows(self):
        # Catches: a write still on its way bringing the sign back after it stopped (the clear before the beat).
        board = FakeBoard(slow=True)
        board.release.clear()
        _, signs = self.make(board=board, interval=0.5)
        signs.start("OMI-1")
        self.assertTrue(board.started.wait(timeout=5))
        stopped = threading.Event()

        def stop():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop, daemon=True)
        thread.start()
        # While the beat is on its way nothing is cleared yet.
        self.assertFalse(wait_for(lambda: board.snapshot()[1], timeout=0.3))
        self.assertFalse(stopped.is_set())
        board.release.set()
        self.assertTrue(stopped.wait(timeout=5))
        thread.join(timeout=5)
        beats, clears = board.snapshot()
        self.assertEqual(clears, ["OMI-1"])
        self.assertTrue(all("OMI-1" in b for b in beats))   # the slow beat landed before the clear
        count = len(beats)
        time.sleep(0.3)
        self.assertEqual(len(board.snapshot()[0]), count)   # no beat with the key follows

    def test_second_start_after_the_last_stop_writes_again(self):
        # Catches: the thread ending with the last key and never restarting for a later start — here the
        # start lands while the ended thread is still unwinding, before it could be seen dead: `_run`
        # frees the thread reference under the condition before returning, so the start spawns a new one.
        board, signs = self.make(interval=30)
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.stop("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[1] == ["OMI-1"]))
        signs.start("OMI-2")
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:] == [{"OMI-2": "working"}]), board.snapshot())
        signs.stop("OMI-2")

    def test_stop_of_one_of_two_keys_during_a_slow_beat_waits_for_one_write(self):
        # Catches: `stop` marking the states dirty, so with another key still signed the writer starts
        # a second slow write before the waiting stop wakes: the task blocked for two writes.
        board = FakeBoard(slow=True)
        board.release.clear()
        _, signs = self.make(board=board, interval=0.5)
        signs.start("OMI-1")
        signs.start("OMI-2")
        self.assertTrue(board.started.wait(timeout=5))
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        # Let the stop cut in while the beat is on its way (it must now wait on the condition).
        time.sleep(0.3)
        self.assertFalse(stopped.is_set())
        board.release.set()
        self.assertTrue(stopped.wait(timeout=5))
        thread.join(timeout=5)
        # The clear came right after the one write on its way, not after a second beat.
        self.assertEqual(board.snapshot()[1], ["OMI-1"])
        self.assertEqual(len(board.snapshot()[0]), 1)
        signs.stop("OMI-2")

    def test_board_that_raises_on_each_call_raises_nowhere_and_the_next_write_still_comes(self):
        # Catches: a failed sign write failing the task, or killing the thread so no later write comes.
        class FlakyBoard(FakeBoard):
            def __init__(self):
                super().__init__()
                self.attempts = 0

            def live_beat(self, states):
                self.attempts += 1
                if self.attempts == 1:
                    raise RuntimeError("board down")
                super().live_beat(states)

            def live_clear(self, key):
                raise RuntimeError("board down")

        board = FlakyBoard()
        _, signs = self.make(board=board, interval=0.05)
        signs.start("OMI-1")                       # must not raise
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}], timeout=2))
        signs.waiting("OMI-1")                     # must not raise
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:] == [{"OMI-1": "waiting_slot"}], timeout=2))
        signs.stop("OMI-1")                        # must not raise even though the clear raises
        self.assertEqual(board.snapshot()[1], [])  # the clear raised, so nothing recorded

    def test_stop_of_an_unstarted_key_clears_nothing(self):
        # Catches: `stop` clearing a sign this command does not own (or raising on one never started).
        board, signs = self.make(interval=30)
        signs.stop("OMI-9")          # never started: no raise, no clear
        self.assertEqual(board.snapshot(), ([], []))
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.stop("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[1] == ["OMI-1"]))
        signs.stop("OMI-1")          # a second stop: no second clear
        time.sleep(0.2)
        self.assertEqual(board.snapshot()[1], ["OMI-1"])

    def test_start_waiting_working_return_at_once_during_a_slow_beat(self):
        # Catches: a state change blocking on a write on its way, slowing the task.
        board = FakeBoard(slow=True)
        board.release.clear()
        _, signs = self.make(board=board, interval=30)
        signs.start("OMI-1")
        self.assertTrue(board.started.wait(timeout=5))
        began = time.time()
        signs.waiting("OMI-1")
        signs.working("OMI-1")
        signs.start("OMI-2")
        self.assertLess(time.time() - began, 2)
        board.release.set()
        self.assertTrue(wait_for(lambda: any(b.get("OMI-2") == "working" for b in board.snapshot()[0])))
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:][0].get("OMI-1") == "working"))
        signs.stop("OMI-1")
        signs.stop("OMI-2")


if __name__ == "__main__":
    unittest.main()
