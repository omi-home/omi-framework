"""omi_board.entry.web.quota_poller: the quota-poller thread behind make_server."""
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from helpers import make_root, run_cli
from omi_board.entry.web import quota_poller
from omi_board.entry.web import server
from omi_board.shared.domain.errors import BoardError


class QuotaPoller(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")

    def tearDown(self):
        self._tmp.cleanup()

    def test_poll_tick_refreshes_due_and_waits_the_failed(self):
        # Catches: the tick reading accounts that are not due, or retrying a failed account before its interval.
        calls = []

        def due(p, now, last_try):
            calls.append(("due", dict(last_try)))
            return ["sub"]

        def refresh(p, name, actor, now):
            calls.append(("refresh", name, actor, p.quota.conn.in_transaction))
            raise BoardError("no rate-limit headers in the probe answer (HTTP 401)")

        with mock.patch.object(quota_poller.quota_due, "due", side_effect=due), \
                mock.patch.object(quota_poller.quota_refresh, "refresh", side_effect=refresh):
            conn = quota_poller.open_board(self.root)
            try:
                last_try = {}
                quota_poller._poll_tick(conn, last_try)
                tried = dict(last_try)
                quota_poller._poll_tick(conn, last_try)
            finally:
                conn.close()
        self.assertEqual(calls[0], ("due", {}))
        self.assertEqual(calls[1], ("refresh", "sub", "web", False))
        self.assertEqual(calls[2][0], "due")
        self.assertEqual(set(calls[2][1]), {"sub"})   # the failed read waits its interval
        self.assertEqual(set(last_try), {"sub"})

    def test_poller_refreshes_due_account_and_stops(self):
        # Catches: the poller reading accounts that are not due, dying on a failed read or a locked board, retrying a
        # failed account before its interval, or outliving the server.
        calls, ticked = [], threading.Event()

        def due(p, now, last_try):
            calls.append(("due", dict(last_try)))
            if len([c for c in calls if c[0] == "due"]) == 3:
                ticked.set()
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return ["sub"]

        def refresh(p, name, actor, now):
            calls.append(("refresh", name, actor, p.quota.conn.in_transaction))
            raise BoardError("no rate-limit headers in the probe answer (HTTP 401)")

        with mock.patch.object(quota_poller, "POLLER_SECONDS", 0.05), mock.patch.object(quota_poller.quota_due, "due", side_effect=due), \
                mock.patch.object(quota_poller.quota_refresh, "refresh", side_effect=refresh):
            made = server.make_server(self.root, 0)
            try:
                poller = next(t for t in threading.enumerate() if t.name == "quota-poller")
                self.assertTrue(poller.daemon)
                self.assertTrue(ticked.wait(5))
            finally:
                made.server_close()
            poller.join(2)
            self.assertFalse(poller.is_alive())
        self.assertEqual(calls[0], ("due", {}))
        self.assertEqual(calls[1], ("due", {}))   # a locked tick tries nothing and remembers nothing
        self.assertEqual(calls[2], ("refresh", "sub", "web", False))
        self.assertEqual(set(calls[3][1]), {"sub"})   # the failed read waits its interval
        self.assertEqual([c for c in calls if c[0] == "refresh"], [("refresh", "sub", "web", False)] *
                         len([c for c in calls if c[0] == "refresh"]))

    def test_poller_survives_unexpected_error(self):
        # Catches: an error other than BoardError / OperationalError (a broken HTTP answer, a board that fails to
        # open) silently ending the poller thread, so the quota goes stale until the server restarts.
        dues, refreshes, ticked = [], [], threading.Event()
        opens = []
        real_open = quota_poller.open_board

        def open_board(root):
            opens.append(root)
            if len(opens) == 1:
                raise BoardError("no board")
            return real_open(root)

        def due(p, now, last_try):
            dues.append(dict(last_try))
            if len(dues) == 3:
                ticked.set()
            return ["sub"]

        def refresh(p, name, actor, now):
            refreshes.append(name)
            raise RuntimeError("IncompleteRead")

        with mock.patch.object(quota_poller, "POLLER_SECONDS", 0.05), mock.patch.object(quota_poller.quota_due, "due", side_effect=due), \
                mock.patch.object(quota_poller.quota_refresh, "refresh", side_effect=refresh), \
                mock.patch.object(quota_poller, "open_board", side_effect=open_board):
            made = server.make_server(self.root, 0)
            try:
                poller = next(t for t in threading.enumerate() if t.name == "quota-poller")
                self.assertTrue(ticked.wait(5))
                self.assertTrue(poller.is_alive())
            finally:
                made.server_close()
            poller.join(2)
            self.assertFalse(poller.is_alive())
        self.assertEqual(dues[0], {})
        self.assertEqual(set(dues[1]), {"sub"})   # the failed account still waits its interval
        self.assertGreaterEqual(len(refreshes), 2)


if __name__ == "__main__":
    unittest.main()
