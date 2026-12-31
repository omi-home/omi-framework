"""LiveSigns (shared/adapters/live_signs): signs of life on one thread, dropped on failure, cleared on stop."""
import helpers  # noqa: F401  puts scripts/ on sys.path, so a test file run alone imports omi_squad
import threading
import time
import unittest

from omi_squad.shared.adapters.live_signs import LiveSigns


class FakeBoard:
    """Records beats and clears; `slow` blocks the beat on an event."""

    def __init__(self, slow=False):
        self.lock = threading.Lock()
        self.beats = []      # list of dict copies
        self.clears = []     # list of keys
        self.slow = slow
        self.started = threading.Event()   # set when a beat begins (slow mode)
        self.release = threading.Event()   # the test releases a slow beat
        if slow:
            self.release.set()

    def live_beat(self, states):
        if self.slow:
            self.started.set()
            self.release.wait(timeout=10)
        with self.lock:
            self.beats.append(dict(states))

    def live_clear(self, key):
        with self.lock:
            self.clears.append(key)

    def snapshot(self):
        with self.lock:
            return [dict(b) for b in self.beats], list(self.clears)


class GatedBoard:
    """Beats block on a per-beat gate event; every call lands in one ordered log."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events = []          # ("beat", states) / ("clear", key), in the order the calls landed
        self.beat_no = 0
        self.gates = {}           # beat number -> event that beat waits on
        self.entered = {}         # beat number -> event set when that beat starts
        self.clear_gate = threading.Event()
        self.clear_gate.set()
        self.clear_entered = threading.Event()

    def gate(self, n):
        with self.lock:
            return self.gates.setdefault(n, threading.Event())

    def entered_event(self, n):
        with self.lock:
            return self.entered.setdefault(n, threading.Event())

    def live_beat(self, states):
        with self.lock:
            self.beat_no += 1
            n = self.beat_no
            gate = self.gates.setdefault(n, threading.Event())
            self.entered.setdefault(n, threading.Event()).set()
        gate.wait(timeout=10)
        with self.lock:
            self.events.append(("beat", dict(states)))

    def live_clear(self, key):
        self.clear_entered.set()
        self.clear_gate.wait(timeout=10)
        with self.lock:
            self.events.append(("clear", key))

    def snapshot(self):
        with self.lock:
            return list(self.events)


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
        signs = LiveSigns(board, interval=interval)
        return board, signs

    def open_gates(self, board, *ns):
        """Every gate a test closed is opened before it ends, also when it fails."""
        for n in ns:
            board.gate(n).set()
        board.clear_gate.set()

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
        self.addCleanup(board.release.set)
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
        # Catches: the thread ending with the last key and never restarting for a later start.
        board, signs = self.make(interval=30)
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        writer = signs._thread
        signs.stop("OMI-1")
        writer.join(timeout=5)
        self.assertTrue(wait_for(lambda: board.snapshot()[1] == ["OMI-1"]))
        signs.start("OMI-2")
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:] == [{"OMI-2": "working"}]), board.snapshot())
        signs.stop("OMI-2")

    def test_stop_of_one_of_two_keys_during_a_slow_beat_waits_for_one_write(self):
        # Catches: `stop` waiting for the writes after the one on its way instead of that one only:
        # start OMI-1, wait for beat 1 to enter, start OMI-2, open gate 1 — beat 2 then always holds
        # both keys. While beat 2 is blocked and stop waits, OMI-2 changes again so beat 3 must
        # follow; the stop must return while gate 3 is still closed.
        board = GatedBoard()
        _, signs = self.make(board=board, interval=30)
        self.addCleanup(self.open_gates, board, 1, 2, 3, 4)
        gate1 = board.gate(1)
        entered1 = board.entered_event(1)
        entered2 = board.entered_event(2)
        entered3 = board.entered_event(3)
        gate2 = board.gate(2)
        gate3 = board.gate(3)
        signs.start("OMI-1")
        self.assertTrue(entered1.wait(timeout=5), board.snapshot())
        signs.start("OMI-2")
        gate1.set()
        self.assertTrue(entered2.wait(timeout=5), board.snapshot())   # beat 2 holds both keys
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        self.assertTrue(wait_for(lambda: "OMI-1" not in signs._states), signs._states)
        signs.waiting("OMI-2")   # beat 3 must follow beat 2
        # The stop waits for beat 2, the write on its way: nothing is set while it is blocked.
        self.assertFalse(stopped.wait(timeout=0.3), board.snapshot())
        gate2.set()   # beat 2 lands, beat 3 starts and blocks on gate 3
        self.assertTrue(entered3.wait(timeout=5), board.snapshot())
        self.assertTrue(stopped.wait(timeout=5), board.snapshot())   # returns while gate 3 is closed
        thread.join(timeout=5)
        self.assertIn(("clear", "OMI-1"), board.snapshot())
        gate3.set()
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

    def test_stop_waits_for_the_beat_on_its_way_when_another_key_changes(self):
        # Catches: a cleared sign coming back — `stop` wakes from another key's notify while its beat
        # is on its way, clears early, and the beat then writes the stopped key again.
        board = GatedBoard()
        _, signs = self.make(board=board, interval=30)
        self.addCleanup(self.open_gates, board, 1, 2, 3, 4)
        gate1 = board.gate(1)
        entered1 = board.entered_event(1)
        entered2 = board.entered_event(2)
        signs.start("OMI-1")
        self.assertTrue(entered1.wait(timeout=5), board.snapshot())
        signs.start("OMI-2")
        gate1.set()
        self.assertTrue(entered2.wait(timeout=5), board.snapshot())   # beat 2 (both keys) on its way
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        self.assertTrue(wait_for(lambda: "OMI-1" not in signs._states), signs._states)
        signs.waiting("OMI-2")   # wakes the waiting stop without finishing the beat
        self.assertFalse(stopped.wait(timeout=0.3), board.snapshot())
        self.assertNotIn(("clear", "OMI-1"), board.snapshot())
        board.gate(2).set()
        self.assertTrue(stopped.wait(timeout=5), board.snapshot())
        thread.join(timeout=5)
        events = board.snapshot()
        # The beat landed before the clear, and no beat with OMI-1 follows the clear.
        clear_at = events.index(("clear", "OMI-1"))
        self.assertIn("OMI-1", events[clear_at - 1][1])
        self.assertTrue(all("OMI-1" not in ev[1] for ev in events[clear_at + 1:] if ev[0] == "beat"))
        board.gate(3).set()
        signs.stop("OMI-2")

    def test_waiting_returns_while_a_clear_is_blocked(self):
        # Catches: `live_clear` holding the condition, so every other task's state change blocks
        # behind a slow board call for up to 10 seconds.
        board = GatedBoard()
        board.clear_gate.clear()
        _, signs = self.make(board=board, interval=30)
        self.addCleanup(self.open_gates, board, 1, 2, 3, 4)
        gate1 = board.gate(1)
        entered1 = board.entered_event(1)
        entered2 = board.entered_event(2)
        signs.start("OMI-1")
        self.assertTrue(entered1.wait(timeout=5), board.snapshot())
        signs.start("OMI-2")
        gate1.set()
        self.assertTrue(entered2.wait(timeout=5), board.snapshot())   # beat 2 holds both keys
        board.gate(2).set()
        self.assertTrue(wait_for(lambda: ("beat", {"OMI-1": "working", "OMI-2": "working"})
                                 in board.snapshot()), board.snapshot())
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        self.assertTrue(board.clear_entered.wait(timeout=5), board.snapshot())
        began = time.time()
        signs.waiting("OMI-2")   # must return at once though the clear is still blocked
        self.assertLess(time.time() - began, 2)
        board.clear_gate.set()
        self.assertTrue(stopped.wait(timeout=5), board.snapshot())
        thread.join(timeout=5)
        # Open every beat gate: the waiting state change lands in a following beat.
        for n in (2, 3, 4):
            board.gate(n).set()
        self.assertTrue(wait_for(lambda: any(ev == ("beat", {"OMI-2": "waiting_slot"})
                                             for ev in board.snapshot())), board.snapshot())
        signs.stop("OMI-2")

    def test_start_after_a_thread_start_failure_writes(self):
        # Catches: `_thread` set before `Thread.start()` runs, so a failed start leaves a dead
        # reference no later `start` replaces: the command signs nothing until it ends.
        from unittest import mock
        board, signs = self.make(interval=30)
        real_thread = threading.Thread
        raised = []

        def flaky(*args, **kwargs):
            thread = real_thread(*args, **kwargs)
            real_start = thread.start

            def start_once():
                if not raised:
                    raised.append(True)
                    raise RuntimeError("can't start new thread")
                return real_start()

            thread.start = start_once
            return thread

        with mock.patch.object(threading, "Thread", side_effect=flaky):
            signs.start("OMI-1")   # must not raise, and must leave no thread reference behind
            self.assertEqual(raised, [True])
            signs.start("OMI-2")
        self.assertTrue(wait_for(lambda: any(b.get("OMI-2") == "working" for b in board.snapshot()[0])),
                        board.snapshot())
        signs.stop("OMI-1")
        signs.stop("OMI-2")

    def test_start_waiting_working_return_at_once_during_a_slow_beat(self):
        # Catches: a state change blocking on a write on its way, slowing the task.
        board = FakeBoard(slow=True)
        board.release.clear()
        self.addCleanup(board.release.set)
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

    def test_progress_is_read_on_each_beat_outside_the_lock(self):
        # Catches: a count read only once, or read under the lock so another sign change waits for it.
        board = FakeBoard()
        entered, release = threading.Event(), threading.Event()
        reads = []

        def read():
            reads.append(1)
            if len(reads) == 1:
                entered.set()
                release.wait(timeout=5)
            return 14, 36

        _, signs = self.make(board=board, interval=0.02)
        self.addCleanup(release.set)
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.progress("OMI-1", read)
        self.assertTrue(entered.wait(timeout=5), board.snapshot())
        began = time.time()
        signs.waiting("OMI-1")
        self.assertLess(time.time() - began, 2)
        release.set()
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:] == [{"OMI-1": ("waiting_slot", (14, 36))}],
                                 timeout=5), board.snapshot())
        self.assertTrue(wait_for(lambda: len(reads) >= 2, timeout=2))
        signs.stop("OMI-1")

    def test_progress_does_not_beat_oftener_than_the_interval(self):
        # Catches: setting a read waking the writer at once, so a beat arrives sooner than every 30 s.
        board, signs = self.make(interval=30)
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.progress("OMI-1", lambda: (14, 36))
        time.sleep(0.2)
        self.assertEqual(board.snapshot()[0], [{"OMI-1": "working"}])
        signs.stop("OMI-1")

    def test_stop_forgets_the_progress(self):
        # Catches: a restarted key still sending the old count after stop.
        board, signs = self.make(interval=0.02)
        signs.start("OMI-1")
        signs.progress("OMI-1", lambda: (14, 36))
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:] == [{"OMI-1": ("working", (14, 36))}]))
        signs.stop("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[1] == ["OMI-1"]))
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0][-1:] == [{"OMI-1": "working"}]))
        signs.stop("OMI-1")

    def test_progress_read_that_raises_sends_the_beat_without_a_count(self):
        # Catches: a broken read stopping the beat or killing the writer thread.
        board, signs = self.make(interval=0.02)
        signs.start("OMI-1")
        self.assertIsNone(signs.progress("OMI-1", lambda: 1 / 0))
        self.assertTrue(wait_for(lambda: len(board.snapshot()[0]) >= 2, timeout=2))
        self.assertTrue(all(b == {"OMI-1": "working"} for b in board.snapshot()[0]))
        signs.stop("OMI-1")

    def test_progress_of_an_unknown_key_never_raises(self):
        # Catches: `progress` starting a sign nobody started here, or raising on it.
        board, signs = self.make(interval=30)
        signs.progress("OMI-9", lambda: (1, 2))
        signs.stop("OMI-9")
        self.assertEqual(board.snapshot(), ([], []))
        signs.start("OMI-1")
        self.assertTrue(wait_for(lambda: board.snapshot()[0] == [{"OMI-1": "working"}]))
        signs.stop("OMI-1")


if __name__ == "__main__":
    unittest.main()
