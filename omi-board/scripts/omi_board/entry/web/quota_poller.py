"""The quota-poller thread: refreshes stale quotas one at a time on its own connection."""
import sqlite3

from ...entry import wiring
from ...quota.use_cases import due as quota_due, refresh as quota_refresh
from ...shared.adapters.sqlite.connection import open_board
from .routes import ACTOR, _now

POLLER_SECONDS = 60


def _poll_tick(conn, last_try: dict[str, str]) -> None:
    """Refresh every due account, one at a time. A failed read (BoardError on the account's `last_error`, or any
    unexpected error such as a broken HTTP answer) waits a full interval (`last_try`); a locked board tries nothing
    more this tick and the next tick asks again."""
    for name in quota_due.due(wiring.quota_ports(conn), _now(), last_try):
        tried = _now()
        try:
            quota_refresh.refresh(wiring.quota_ports(conn), name, ACTOR, tried)
        except sqlite3.OperationalError:
            raise
        except Exception:   # never logged: the message may hold a secret
            pass
        last_try[name] = tried


def _poll(server) -> None:
    """The `quota-poller` thread: a tick every POLLER_SECONDS (the first one after a wait) until the server stops.
    Any error costs one tick, never the thread: the connection is dropped and the next tick opens a new one."""
    conn, last_try = None, {}
    try:
        while not server.stopping.wait(POLLER_SECONDS):
            try:
                conn = conn or open_board(server.root)
                _poll_tick(conn, last_try)
            except Exception:   # a locked board, a board that fails to open, anything unexpected
                if conn is not None:
                    conn.close()
                conn = None
    finally:
        if conn is not None:
            conn.close()
