import tempfile
import unittest
from pathlib import Path

from helpers import make_root

from omi_board.coordination.use_cases.locks import locks as locks_case
from omi_board.coordination.use_cases.queue import queue_add
from omi_board.entry.wiring import coordination_ports, items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.hand_over import hand_over
from omi_board.items.use_cases.history import history as history_case
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


class HandOver(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.conn = open_board(make_root(self.root))
        self.p = items_ports(self.conn)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def _add(self, kind, title, **kw):
        with transaction(self.conn):
            return add_item(self.p, "OMI", kind, title, **kw)

    def _set(self, key, **fields):
        with transaction(self.conn):
            set_fields(self.p, key, "main", **fields)

    def _stage(self, key, stage, status):
        with transaction(self.conn):
            self.conn.execute("UPDATE items SET stage=?, status=? WHERE key=?", (stage, status, key))

    def _files(self, key, *paths):
        with transaction(self.conn):
            set_files(self.p, key, [("modify", path) for path in paths], "main")

    def _lock(self, key):
        with transaction(self.conn):
            self.p.locks.lock(key, "main")

    def _ready_pair(self):
        group = self._add("task", "Group")
        self._set(group, stage="waiting")
        self._files(group, "a.py")
        sub = self._add("task", "Sub", parent=group)
        return group, sub

    def test_each_refusal(self):
        def no_child():
            group, sub = self._ready_pair()
            other = self._add("task", "Other")
            with transaction(self.conn):
                queue_add(coordination_ports(self.conn), group, "main")
            return group, other, f"{other} is no sub-task of {group}"

        def in_queue():
            group, sub = self._ready_pair()
            with transaction(self.conn):
                queue_add(coordination_ports(self.conn), group, "main")
            self._stage(group, "gate", "in_review")
            return group, sub, f"{group} is in the merge queue: run merge first"

        def is_running():
            group, sub = self._ready_pair()
            self._stage(group, "gate", "in_review")
            self._set(sub, stage="waiting")
            return group, sub, f"{group} is running (stage gate): wait for its stop line"

        def not_half_done():
            group, sub = self._ready_pair()
            self._stage(group, "ready", "todo")
            self._set(sub, stage="waiting")
            return group, sub, f"{group} has no started work to hand over"

        def feature_with_a_child_task():
            feature = self._add("feature", "Feature")
            self._set(feature, stage="waiting")
            sub = self._add("task", "Sub", parent=feature)
            return feature, sub, f"{sub} is no sub-task of {feature}"

        def cancelled_only_sub_task():
            group, sub = self._ready_pair()
            self._set(sub, reason="dropped", status="cancelled")
            return group, sub, f"{sub} has already started"

        def sub_started():
            group, sub = self._ready_pair()
            self._set(sub, stage="waiting")
            return group, sub, f"{sub} has already started"

        def done_sub_task_with_no_stage():
            group, sub = self._ready_pair()
            self._set(sub, status="done")
            return group, sub, f"{sub} has already started"

        cases = {
            "SUB_KEY is no child of KEY": no_child,
            "a feature with a child task": feature_with_a_child_task,
            "the group is in the merge queue": in_queue,
            "the group is running": is_running,
            "the group is not half done": not_half_done,
            "the only sub-task is cancelled": cancelled_only_sub_task,
            "the sub-task has already started": sub_started,
            "the sub-task is done with no stage": done_sub_task_with_no_stage,
        }
        for name, setup in cases.items():
            with self.subTest(name):
                group, sub, message = setup()
                with self.assertRaises(BoardError) as caught:
                    with transaction(self.conn):
                        hand_over(self.p, group, sub, "split")
                self.assertEqual(str(caught.exception), message)

    def test_the_sub_task_takes_locks_stage_and_status(self):
        cases = (("waiting", "waiting", "todo", None),
                 ("blocked", "running", "blocked", None),
                 ("ready sub-task", "waiting", "todo", "ready"))
        for name, stage, status, sub_stage in cases:
            with self.subTest(name):
                path = f"{name.replace(' ', '_')}.py"
                group = self._add("task", "Group")
                self._set(group, stage=stage, status=status)
                self._files(group, path)
                sub = self._add("task", "Sub", parent=group)
                self._files(sub, path)
                if sub_stage is not None:
                    self._set(sub, stage=sub_stage)
                self._lock(group)
                with transaction(self.conn):
                    hand_over(self.p, group, sub, "split")

                held = [(l["path"], l["key"]) for l in locks_case(coordination_ports(self.conn))]
                self.assertIn((path, sub), held)
                self.assertNotIn((path, group), held)
                group_row = self.p.items.get_item(group)
                sub_row = self.p.items.get_item(sub)
                self.assertEqual((group_row["status"], group_row["stage"]), ("in_progress", None))
                self.assertEqual((sub_row["status"], sub_row["stage"]), ("in_progress", "waiting"))
                group_events = [(e["field"], e["old"], e["new"], e["actor"])
                                for e in history_case(self.p, group)]
                self.assertIn(("stage", stage, None, "split"), group_events)
                self.assertIn(("handed_over", None, sub, "split"), group_events)
                sub_events = [(e["field"], e["old"], e["new"], e["actor"])
                              for e in history_case(self.p, sub)]
                self.assertIn(("stage", sub_stage, "waiting", "split"), sub_events)
                self.assertIn(("status", "todo", "in_progress", "split"), sub_events)


if __name__ == "__main__":
    unittest.main()
