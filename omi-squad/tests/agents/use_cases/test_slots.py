"""Slot claims between processes: exclusive, a lock with no live holder reclaimed (agents/use_cases/slots)."""
import dataclasses
import tempfile
import threading
import unittest
from pathlib import Path

from helpers import PLUGIN, make_root
from omi_squad.agents.adapters.slot_lock import SlotLock
from omi_squad.agents.use_cases import slots as slots_use
from omi_squad.agents.domain.slot_names import _names
from omi_squad.entry import wiring
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient

SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"


class Slots(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws", {"version": 1})
        self.sq = settings_file.load(self.root)
        self.board = BoardClient(self.root, SCRIPT)

    def tearDown(self):
        slots_dir = self.root / ".omi" / "squad" / "slots"
        for lock in slots_dir.glob("*.lock") if slots_dir.exists() else ():
            SlotLock(self.sq).release(lock.stem)   # frees this process's OS locks before the folder goes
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
            t = threading.Thread(target=lambda k=key: got.append(slots_use.claim(wiring.agents_ports(self.sq, self.board), self.sq, "eng", k, wait=False)))
            threads.append(t); t.start()
        for t in threads:
            t.join()
        taken = [s for s in got if s]
        self.assertEqual(sorted(taken), ["eng-1", "eng-2"])
        self.assertEqual(got.count(""), 6)

    def test_gate_slots_capped_and_reviewers_follow_max_parallel(self):
        sq = dataclasses.replace(self.sq, max_parallel=3, gate_slots=2)
        keys = [self.item("gate") for _ in range(3)]
        self.assertEqual([slots_use.claim(wiring.agents_ports(sq, self.board), sq, "gate", k, wait=False) for k in keys], ["gate-1", "gate-2", ""])
        keys = [self.item("review") for _ in range(3)]
        self.assertEqual([slots_use.claim(wiring.agents_ports(sq, self.board), sq, "rev", k, wait=False) for k in keys], ["rev-1", "rev-2", "rev-3"])
        self.assertEqual(_names(dataclasses.replace(sq, gate_slots=5), "gate"), ["gate-1", "gate-2", "gate-3"])

    def test_legacy_gate_lock_does_not_block(self):
        lock = self.root / ".omi" / "squad" / "slots" / "gate.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text(self.item("gate"), encoding="utf-8")
        self.assertEqual(slots_use.claim(wiring.agents_ports(self.sq, self.board), self.sq, "gate", self.item("gate"), wait=False), "gate-1")

    def test_lock_without_live_holder_is_claimed(self):
        one = dataclasses.replace(self.sq, max_parallel=1, gate_slots=1)
        # Catches: a killed command's lock kept while its item is still at an active stage like `running`.
        dead = self.item("running")
        lock = self.root / ".omi" / "squad" / "slots" / "eng-1.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text(dead, encoding="utf-8")
        mine = self.item("running")
        self.assertEqual(slots_use.claim(wiring.agents_ports(one, self.board), one, "eng", mine, wait=False), "eng-1")
        self.assertEqual(lock.read_text(encoding="utf-8"), mine)

    def test_lock_without_live_holder_is_claimed_by_the_same_item(self):
        one = dataclasses.replace(self.sq, max_parallel=1, gate_slots=1)
        # Catches: the next `fix` of the killed command's own item waiting on the slot it left.
        key = self.item("running")
        lock = self.root / ".omi" / "squad" / "slots" / "eng-1.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text(key, encoding="utf-8")
        self.assertEqual(slots_use.claim(wiring.agents_ports(one, self.board), one, "eng", key, wait=False), "eng-1")
        self.assertEqual(lock.read_text(encoding="utf-8"), key)

    def test_live_lock_kept(self):
        one = dataclasses.replace(self.sq, max_parallel=1, gate_slots=1)
        # Catches: a slot held by a live claim being taken by another.
        holder = self.item("gate")
        self.assertEqual(slots_use.claim(wiring.agents_ports(one, self.board), one, "gate", holder, wait=False), "gate-1")
        self.assertEqual(slots_use.claim(wiring.agents_ports(one, self.board), one, "gate", self.item("gate"), wait=False), "")

    def test_release(self):
        key = self.item("running")
        slot = slots_use.claim(wiring.agents_ports(self.sq, self.board), self.sq, "eng", key, wait=False)
        other = self.item("running")
        self.assertEqual(slots_use.claim(wiring.agents_ports(self.sq, self.board), self.sq, "eng", other, wait=False), "eng-2")
        self.assertEqual(slots_use.claim(wiring.agents_ports(self.sq, self.board), self.sq, "eng", self.item("running"), wait=False), "")
        slots_use.release(wiring.agents_ports(self.sq, self.board), self.sq, slot)
        self.assertEqual(slots_use.claim(wiring.agents_ports(self.sq, self.board), self.sq, "eng", self.item("running"), wait=False), slot)

    def test_gate_claim_signals_waiting_then_working(self):
        # Catches: a gate still waiting for a slot looking like a running gate on the board.
        import dataclasses as dc
        from unittest import mock
        one = dc.replace(self.sq, gate_slots=1, max_parallel=1)
        holder = self.item("gate")
        self.assertEqual(slots_use.claim(wiring.agents_ports(one, self.board), one, "gate", holder, wait=False), "gate-1")
        signs = mock.Mock()
        ports = dc.replace(wiring.agents_ports(one, self.board), signs=signs)
        key = self.item("gate")
        released = []

        def free_slot():
            slots_use.release(wiring.agents_ports(one, self.board), one, "gate-1")
            released.append(True)

        timer = threading.Timer(0.2, free_slot)
        with mock.patch.object(slots_use, "POLL_SECONDS", 0.05):
            timer.start()
            try:
                slot = slots_use.claim(ports, one, "gate", key)
            finally:
                timer.cancel()
        self.assertEqual(slot, "gate-1")
        self.assertEqual(signs.method_calls, [mock.call.waiting(key), mock.call.working(key)])

    def test_gate_claim_signals_nothing_when_the_slot_is_free_at_once(self):
        # Catches: `working` written for a gate that never waited (a spurious state change).
        import dataclasses as dc
        from unittest import mock
        one = dc.replace(self.sq, gate_slots=1, max_parallel=1)
        signs = mock.Mock()
        ports = dc.replace(wiring.agents_ports(one, self.board), signs=signs)
        key = self.item("gate")
        self.assertEqual(slots_use.claim(ports, one, "gate", key), "gate-1")
        signs.waiting.assert_not_called()
        signs.working.assert_not_called()

    def test_gate_claim_signals_nothing_when_not_waiting(self):
        # Catches: `waiting` written for a claim that does not wait (`wait=False`).
        import dataclasses as dc
        from unittest import mock
        one = dc.replace(self.sq, gate_slots=1, max_parallel=1)
        self.assertEqual(slots_use.claim(wiring.agents_ports(one, self.board), one, "gate", self.item("gate"), wait=False), "gate-1")
        signs = mock.Mock()
        ports = dc.replace(wiring.agents_ports(one, self.board), signs=signs)
        self.assertEqual(slots_use.claim(ports, one, "gate", self.item("gate"), wait=False), "")
        signs.waiting.assert_not_called()
        signs.working.assert_not_called()

    def test_eng_claim_never_signals(self):
        # Catches: an engineer slot wait flipping the item to `waiting_slot`, which the page reads as a gate wait.
        import dataclasses as dc
        from unittest import mock
        one = dc.replace(self.sq, max_parallel=1, gate_slots=1)
        self.assertEqual(slots_use.claim(wiring.agents_ports(one, self.board), one, "eng", self.item("running"), wait=False), "eng-1")
        signs = mock.Mock()
        ports = dc.replace(wiring.agents_ports(one, self.board), signs=signs)
        key = self.item("running")

        def free_slot():
            slots_use.release(wiring.agents_ports(one, self.board), one, "eng-1")

        timer = threading.Timer(0.2, free_slot)
        with mock.patch.object(slots_use, "POLL_SECONDS", 0.05):
            timer.start()
            try:
                slot = slots_use.claim(ports, one, "eng", key)
            finally:
                timer.cancel()
        self.assertEqual(slot, "eng-1")
        signs.waiting.assert_not_called()
        signs.working.assert_not_called()


if __name__ == "__main__":
    unittest.main()
