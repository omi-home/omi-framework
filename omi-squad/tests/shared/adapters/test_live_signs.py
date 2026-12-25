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


class GatedBoard:
    """Beats block on a per-beat gate event, clears optionally block too; every call lands in one ordered log."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events = []          # ("beat", states) / ("clear", key), in the order the calls landed
        self.beat_no = 0
        self.gates = {}           # beat number -> event that beat waits on
        self.entered = {}         # beat number -> event set when that beat starts
        self.recorded = threading.Event()
        self.block_clears = False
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
            self.recorded.set()

    def live_clear(self, key):
        self.clear_entered.set()
        if self.block_clears:
            self.clear_gate.wait(timeout=10)
        with self.lock:
            self.events.append(("clear", key))
            self.recorded.set()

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
        # Catches: `stop` waiting for a second write instead of the one on its way: start both keys,
        # wait for a beat holding both, block the next beat, and `stop` must return while that next
        # beat is still blocked — after the beat on its way, not after the one after.
        board = GatedBoard()
        _, signs = self.make(board=board, interval=30)
        gate1 = board.gate(1)
        signs.start("OMI-1")
        signs.start("OMI-2")
        self.assertTrue(board.entered_event(1).wait(timeout=5), board.snapshot())
        gate1.set()
        self.assertTrue(wait_for(lambda: board.snapshot() == [("beat", {"OMI-1": "working",
                                                                         "OMI-2": "working"})]),
                        board.snapshot())
        gate2 = board.gate(2)
        entered2 = board.entered_event(2)
        signs.waiting("OMI-2")   # starts the gated beat 2, holding both keys
        self.assertTrue(entered2.wait(timeout=5), board.snapshot())
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        # The stop waits for beat 2, the write on its way: nothing is set while it is blocked.
        self.assertFalse(stopped.wait(timeout=0.3), board.snapshot())
        gate2.set()   # beat 2 lands: the stop must now return, not trail a further beat
        self.assertTrue(stopped.wait(timeout=5), board.snapshot())
        thread.join(timeout=5)
        self.assertIn(("clear", "OMI-1"), board.snapshot())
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
        gate1 = board.gate(1)
        entered1 = board.entered_event(1)
        signs.start("OMI-1")
        signs.start("OMI-2")
        self.assertTrue(entered1.wait(timeout=5), board.snapshot())   # beat 1 (both keys) on its way
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        signs.waiting("OMI-2")   # wakes the waiting stop without finishing the beat
        self.assertFalse(stopped.wait(timeout=0.3), board.snapshot())
        self.assertNotIn(("clear", "OMI-1"), board.snapshot())
        gate1.set()
        self.assertTrue(stopped.wait(timeout=5), board.snapshot())
        thread.join(timeout=5)
        events = board.snapshot()
        # The beat landed before the clear, and no beat with OMI-1 follows the clear.
        clear_at = events.index(("clear", "OMI-1"))
        self.assertIn("OMI-1", events[clear_at - 1][1])
        self.assertTrue(all("OMI-1" not in ev[1] for ev in events[clear_at + 1:] if ev[0] == "beat"))
        signs.stop("OMI-2")

    def test_waiting_returns_while_a_clear_is_blocked(self):
        # Catches: `live_clear` holding the condition, so every other task's state change blocks
        # behind a slow board call for up to 10 seconds.
        board = GatedBoard()
        board.block_clears = True
        board.clear_gate.clear()
        _, signs = self.make(board=board, interval=30)
        gate1 = board.gate(1)
        signs.start("OMI-1")
        signs.start("OMI-2")
        self.assertTrue(board.entered_event(1).wait(timeout=5), board.snapshot())
        gate1.set()
        self.assertTrue(wait_for(lambda: board.snapshot() == [("beat", {"OMI-1": "working",
                                                                         "OMI-2": "working"})]),
                        board.snapshot())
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

    def test_second_start_during_the_writer_unwind_writes(self):
        # Catches: `_run` freeing the thread reference only after returning, so a `start` in the
        # unwind window sees a live thread, spawns none and notifies nobody: the new key never signs.
        from omi_squad.shared.adapters import live_signs as live_mod

        class SignBoard(FakeBoard):
            def __init__(self):
                super().__init__()
                self.gate = threading.Event()
                self.gate.set()
                self.entered = threading.Event()

            def live_beat(self, states):
                self.entered.set()
                self.gate.wait(timeout=10)
                super().live_beat(states)

        board = SignBoard()
        _, signs = self.make(board=board, interval=30)
        signs.start("OMI-1")
        self.assertTrue(board.entered.wait(timeout=5), board.snapshot())
        board.gate.clear()
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        signs.start("OMI-2")   # while the writer is still unwinding after beat 1
        board.gate.set()
        self.assertTrue(stopped.wait(timeout=5), board.snapshot())
        thread.join(timeout=5)
        self.assertTrue(wait_for(lambda: any(b.get("OMI-2") == "working" for b in board.snapshot()[0])),
                        board.snapshot())
        signs.stop("OMI-2")

    def test_stop_returns_after_the_beat_on_its_way_not_the_next(self):
        # Catches: `stop` marking the states dirty, so with another key still signed the writer starts
        # a second write before the waiting stop wakes and the task trails two writes: the stop must
        # return while the next beat is still blocked, not after it.
        board = GatedBoard()
        _, signs = self.make(board=board, interval=30)
        gate1 = board.gate(1)
        signs.start("OMI-1")
        signs.start("OMI-2")
        self.assertTrue(board.entered_event(1).wait(timeout=5), board.snapshot())
        gate1.set()
        self.assertTrue(wait_for(lambda: board.snapshot() == [("beat", {"OMI-1": "working",
                                                                         "OMI-2": "working"})]),
                        board.snapshot())
        gate2 = board.gate(2)
        entered2 = board.entered_event(2)
        signs.waiting("OMI-2")   # starts the gated beat 2, holding both keys
        self.assertTrue(entered2.wait(timeout=5), board.snapshot())
        stopped = threading.Event()

        def stop_one():
            signs.stop("OMI-1")
            stopped.set()

        thread = threading.Thread(target=stop_one, daemon=True)
        thread.start()
        # The stop waits for beat 2, the write on its way: nothing is set while it is blocked.
        self.assertFalse(stopped.wait(timeout=0.3), board.snapshot())
        gate2.set()   # beat 2 lands: the stop must now return, not trail a further beat
        self.assertTrue(stopped.wait(timeout=5), board.snapshot())
        thread.join(timeout=5)
        self.assertIn(("clear", "OMI-1"), board.snapshot())
        signs.stop("OMI-2")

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
