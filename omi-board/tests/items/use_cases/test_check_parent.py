import tempfile
import unittest
from pathlib import Path

from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.check_parent import check
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


class CheckParent(unittest.TestCase):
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

    def _row(self, key):
        return self.p.items.get_item(key)

    def _set(self, key, **f):
        with transaction(self.conn):
            set_fields(self.p, key, "main", **f)

    def _stage(self, key, stage, status):
        with transaction(self.conn):
            self.conn.execute("UPDATE items SET stage=?, status=? WHERE key=?", (stage, status, key))

    def _runs(self, key):
        with transaction(self.conn):
            self.conn.execute("INSERT INTO agent_runs(item_id, slot) VALUES (?, 'eng-1')",
                              (self._row(key)["id"],))

    def _queue(self, key):
        with transaction(self.conn):
            self.conn.execute("INSERT INTO merge_queue(item_id) VALUES (?)", (self._row(key)["id"],))

    def _task_parent(self):
        feature = self._add("feature", "F")
        return self._add("task", "P", parent=feature)

    def test_each_refusal(self):
        def non_task_child():
            parent = self._task_parent()
            return ("bug", self._row(parent), None,
                    f"a bug cannot be in {parent}: a task, bug or chore holds only tasks")

        def second_level():
            feature = self._add("feature", "F")
            grand = self._add("task", "G", parent=feature)
            parent = self._add("task", "P", parent=grand)
            return ("task", self._row(parent), None,
                    f"{parent} is a sub-task of {grand}: only one level is allowed")

        def moved_item_with_children():
            parent = self._task_parent()
            item = self._add("task", "I")
            self._add("task", "C", parent=item)
            return ("task", self._row(parent), self._row(item),
                    f"{item} has sub-tasks: only one level is allowed")

        def running_parent():
            parent = self._task_parent()
            self._stage(parent, "gate", "in_review")
            return ("task", self._row(parent), None,
                    f"{parent} is running (stage gate): wait for its stop line, then add the sub-tasks")

        def queued_parent():
            parent = self._task_parent()
            self._queue(parent)
            return ("task", self._row(parent), None,
                    f"{parent} is in the merge queue: run merge first")

        def cancelled_parent():
            parent = self._task_parent()
            self._set(parent, status="cancelled", reason="dropped")
            return ("task", self._row(parent), None,
                    f"{parent} is cancelled: it cannot be split; add an item beside it")

        def done_parent():
            parent = self._task_parent()
            self._set(parent, status="done")
            return ("task", self._row(parent), None,
                    f"{parent} is done: it cannot be split; add an item beside it")

        def started_parent_with_no_stage():
            parent = self._task_parent()
            self._runs(parent)
            return ("task", self._row(parent), None,
                    f"{parent} has started work and waits to run again: run it to its next stop, then add the sub-tasks")

        def started_parent_at_ready():
            parent = self._task_parent()
            self._stage(parent, "ready", "todo")
            self._runs(parent)
            return ("task", self._row(parent), None,
                    f"{parent} has started work and waits to run again: run it to its next stop, then add the sub-tasks")

        def moved_item_with_only_cancelled_children():
            parent = self._task_parent()
            item = self._add("task", "I")
            child = self._add("task", "C", parent=item)
            self._set(child, status="cancelled", reason="dropped")
            return ("task", self._row(parent), self._row(item),
                    f"{item} has sub-tasks: only one level is allowed")

        cases = {
            "a non-task child": non_task_child,
            "P is a sub-task": second_level,
            "the moved item has children": moved_item_with_children,
            "the moved item has only cancelled children": moved_item_with_only_cancelled_children,
            "P is running": running_parent,
            "P is in the merge queue": queued_parent,
            "P is cancelled": cancelled_parent,
            "P is done with no group": done_parent,
            "P has runs and no stage": started_parent_with_no_stage,
            "P has runs at stage ready": started_parent_at_ready,
        }
        for name, setup in cases.items():
            with self.subTest(name):
                kind, parent_row, item, message = setup()
                with self.assertRaises(BoardError) as caught:
                    check(self.p, kind, parent_row, item)
                self.assertEqual(str(caught.exception), message)

    def test_allowed_parents(self):
        def feature_parent():
            return ("task", self._row(self._add("feature", "F")), None)

        def epic_parent():
            return ("feature", self._row(self._add("epic", "E")), None)

        def no_parent():
            return ("task", None, None)

        def fresh_task():
            return ("task", self._row(self._task_parent()), None)

        def blocked_task():
            parent = self._task_parent()
            self._set(parent, status="blocked")
            return ("task", self._row(parent), None)

        def waiting_task():
            parent = self._task_parent()
            self._stage(parent, "waiting", "todo")
            return ("task", self._row(parent), None)

        def done_group():
            parent = self._task_parent()
            child = self._add("task", "S", parent=parent)
            self._set(child, status="done")
            return ("task", self._row(parent), None)

        def started_group():
            parent = self._task_parent()
            self._add("task", "S", parent=parent)
            self._stage(parent, "ready", "todo")
            self._runs(parent)
            return ("task", self._row(parent), None)

        cases = {
            "a feature parent": feature_parent,
            "an epic parent for a feature": epic_parent,
            "no parent": no_parent,
            "a fresh task": fresh_task,
            "a blocked task": blocked_task,
            "a task waiting": waiting_task,
            "a done group": done_group,
            "a group with runs at ready": started_group,
        }
        for name, setup in cases.items():
            with self.subTest(name):
                kind, parent_row, item = setup()
                check(self.p, kind, parent_row, item)
