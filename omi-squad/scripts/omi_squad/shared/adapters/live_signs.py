"""Live signs: one thread writes every item this command works on, at once and then every interval.

`start` sets `working`; `waiting`/`working` change a started key's state. No method raises: every
board failure is dropped, so a failed sign write never stops or slows a task.
"""
import threading

WORKING = "working"
WAITING = "waiting_slot"


class LiveSigns:
    def __init__(self, board, interval: float = 30):
        self.board = board
        self.interval = interval
        self._cond = threading.Condition()
        self._states: dict[str, str] = {}
        self._thread: threading.Thread | None = None
        self._writing = False
        self._dirty = False

    # -- state changes (return at once; the thread writes) --

    def start(self, key: str) -> None:
        try:
            with self._cond:
                if key in self._states:
                    return
                self._states[key] = WORKING
                self._dirty = True
                if self._thread is not None and not self._thread.is_alive():
                    self._thread = None
                if self._thread is None:
                    self._thread = threading.Thread(target=self._run, name="live-signs", daemon=True)
                    self._thread.start()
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

    def stop(self, key: str) -> None:
        """Take `key` out, wait for a write on its way, then clear it: after this returns no sign of
        `key` is written, and the clear cannot land before a beat still in flight."""
        try:
            with self._cond:
                if key not in self._states:
                    return
                del self._states[key]
                self._dirty = True
                self._cond.notify_all()
                while self._writing:
                    self._cond.wait(timeout=1)
            try:
                self.board.live_clear(key)
            except Exception:   # noqa: BLE001 - dropped: the next run's sign replaces it
                pass
        except Exception:   # noqa: BLE001
            pass

    # -- the writer thread --

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._states:
                    return
                if not self._dirty:
                    self._cond.wait(timeout=self.interval)
                if not self._states:
                    continue
                snapshot = dict(self._states)
                self._writing = True
                self._dirty = False
            try:
                self.board.live_beat(snapshot)
            except Exception:   # noqa: BLE001 - dropped; the next write follows
                pass
            with self._cond:
                self._writing = False
                self._cond.notify_all()
