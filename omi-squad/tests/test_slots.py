"""Slot claims between processes: exclusive, stale locks reclaimed."""
import tempfile
import threading
import unittest
from pathlib import Path

from helpers import PLUGIN, make_root
from omi_squad import config, slots
from omi_squad.board import Board

SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"


class Slots(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1})
        self.sq = config.load(self.root)
        self.board = Board(self.root, SCRIPT)

    def tearDown(self):
        self._tmp.cleanup()

    def item(self, stage):
        key = self.board.call("add", "task", "t")["key"]
        self.board.move_stage(key, stage)
        return key

    def test_claim_exclusive(self):
        # Review Focus 1: parallel claims never share a slot.
        keys = [self.item("running") for _ in range(8)]
        got, threads = [], []
        for key in keys:
            t = threading.Thread(target=lambda k=key: got.append(slots.claim(self.sq, self.board, "eng", k, wait=False)))
            threads.append(t); t.start()
        for t in threads:
            t.join()
        taken = [s for s in got if s]
        self.assertEqual(sorted(taken), ["eng-1", "eng-2"])
        self.assertEqual(got.count(""), 6)

    def test_claim_reclaims_stale(self):
        # Review Focus 1: a lock left by a crashed run (item no longer active) is taken over.
        stale = self.item("ready")
        lock = self.root / ".omi" / "squad" / "slots" / "rev-1.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text(stale, encoding="utf-8")
        mine = self.item("review")
        self.assertEqual(slots.claim(self.sq, self.board, "rev", mine, wait=False), "rev-1")
        self.assertEqual(lock.read_text(encoding="utf-8"), mine)

    def test_active_lock_kept(self):
        # Catches: a lock of an item still in an active stage being stolen.
        holder = self.item("gate")
        self.assertEqual(slots.claim(self.sq, self.board, "gate", holder, wait=False), "gate")
        self.assertEqual(slots.claim(self.sq, self.board, "gate", self.item("gate"), wait=False), "")

    def test_waiting_holder_keeps_its_slot(self):
        # Catches: the slot of an item waiting for main taken over as stale (its session is kept).
        holder = self.item("waiting")
        self.assertEqual(slots.claim(self.sq, self.board, "rev", holder, wait=False), "rev-1")
        self.assertEqual(slots.claim(self.sq, self.board, "rev", self.item("review"), wait=False), "")

    def test_release(self):
        key = self.item("running")
        slot = slots.claim(self.sq, self.board, "eng", key, wait=False)
        other = self.item("running")
        self.assertEqual(slots.claim(self.sq, self.board, "eng", other, wait=False), "eng-2")
        self.assertEqual(slots.claim(self.sq, self.board, "eng", self.item("running"), wait=False), "")
        slots.release(self.sq, slot)
        self.assertEqual(slots.claim(self.sq, self.board, "eng", self.item("running"), wait=False), slot)


if __name__ == "__main__":
    unittest.main()
