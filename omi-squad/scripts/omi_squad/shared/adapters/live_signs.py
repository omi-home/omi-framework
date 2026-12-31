"""Live signs: one thread writes every item this command works on, at once and then every interval.

`start` sets `working`; `waiting`/`working` change a started key's state. No method raises: every
board failure is dropped, so a failed sign write never stops or slows a task.
"""
import threading
from collections.abc import Callable

WORKING = "working"
WAITING = "waiting_slot"


class LiveSigns:
    def __init__(self, board, interval: float = 30):
        self.board = board
        self.interval = interval
        self._cond = threading.Condition()
        self._states: dict[str, str] = {}
        self._progress: dict[str, Callable[[], tuple[int, int] | None]] = {}
        self._thread: threading.Thread | None = None
        self._writing = False
        self._dirty = False
        self._writes = 0

    def start(self, key: str) -> None:
        try:
            with self._cond:
                if key in self._states:
                    return
                self._states[key] = WORKING
                self._dirty = True
                if self._thread is None:
                    thread = threading.Thread(target=self._run, name="live-signs", daemon=True)
                    thread.start()
                    self._thread = thread
                self._cond.notify_all()
        except Exception:   # noqa: BLE001 - a sign never stops the task
            pass

    def waiting(self, key: str) -> None:
        self._set(key, WAITING)

    def working(self, key: str) -> None:
        self._set(key, WORKING)

    def _set(self, key: str, state: str) -> None:
        try:
            with self._cond:
                if key not in self._states or self._states[key] == state:
                    return
                self._states[key] = state
                self._dirty = True
                self._cond.notify_all()
        except Exception:   # noqa: BLE001
            pass

    def progress(self, key: str, read: Callable[[], tuple[int, int] | None]) -> None:
        try:
            with self._cond:
                self._progress[key] = read
        except Exception:   # noqa: BLE001
            pass

    def stop(self, key: str) -> None:
        """Take `key` out, wait for the write on its way (if any) to finish, then clear it: after this
        returns no sign of `key` is written, and the clear cannot land before that beat."""
        try:
            with self._cond:
                self._progress.pop(key, None)
                if key not in self._states:
                    return
                del self._states[key]
                self._cond.notify_all()
                n = self._writes
                while self._writing and self._writes == n:
                    self._cond.wait()
            self.board.live_clear(key)
        except Exception:   # noqa: BLE001 - dropped: the next run's sign replaces it
            pass

    def _run(self) -> None:
        while True:
            with self._cond:
                if not self._states:
                    self._thread = None
                    return
                if not self._dirty:
                    self._cond.wait(timeout=self.interval)
                if not self._states:
                    continue
                snapshot = dict(self._states)
                reads = {key: self._progress.get(key) for key in snapshot}
                self._writing = True
                self._dirty = False
            beats = {}
            for key, state in snapshot.items():
                read = reads[key]
                count = None
                if read is not None:
                    try:
                        count = read()
                    except Exception:   # noqa: BLE001 - a broken read sends the beat without a count
                        count = None
                beats[key] = (state, count) if count is not None else state
            try:
                self.board.live_beat(beats)
            except Exception:   # noqa: BLE001 - dropped; the next write follows
                pass
            with self._cond:
                self._writing = False
                self._writes += 1
                self._cond.notify_all()
