import tempfile
import unittest
from pathlib import Path

from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.check_parent import check, check_repo
from omi_board.items.use_cases.dependencies import add_dependency
from omi_board.items.use_cases.hand_over import hand_over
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

        def cancelled_with_agent_runs():
            parent = self._task_parent()
            self._set(parent, status="cancelled", reason="dropped")
            self._runs(parent)
            return ("task", self._row(parent), None,
                    f"{parent} is cancelled: it cannot be split; add an item beside it")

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
            "P is cancelled with agent runs": cancelled_with_agent_runs,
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

    def test_check_repo(self):
        feature = self._add("feature", "F", repo="sandbox/api")
        bug = self._add("bug", "B", repo="sandbox/api")
        bare = self._add("bug", "B2")
        allowed = [
            ("no parent", "sandbox/api", None),
            ("feature parent", "sandbox/other", self._row(feature)),
            ("same repo", "sandbox/api", self._row(bug)),
            ("both none", None, self._row(bare)),
            ("none and empty", "", self._row(bare)),
        ]
        for name, repo, parent_row in allowed:
            with self.subTest(name):
                check_repo("the sub-task", repo, parent_row)
        refused = [
            ("another repo", "sandbox/other", self._row(bug), "sandbox/other", "OMI-2", "sandbox/api"),
            ("repo under a group without one", "sandbox/api", self._row(bare), "sandbox/api", "OMI-3", "none"),
            ("no repo under a group with one", None, self._row(bug), "none", "OMI-2", "sandbox/api"),
        ]
        for name, repo, parent_row, shown_repo, parent_key, shown_parent in refused:
            with self.subTest(name):
                with self.assertRaises(BoardError) as caught:
                    check_repo("the sub-task", repo, parent_row)
                self.assertEqual(str(caught.exception), (
                    f"the sub-task is in repo {shown_repo}, {parent_key} in {shown_parent}: "
                    "a sub-task works in the repo of its group; give both the same --repo"
                ))

    def test_a_move_that_closes_a_cycle_is_refused(self):
        def t_depends_on_x_x_depends_on_g():
            feature = self._add("feature", "F")
            group = self._add("task", "G", parent=feature)
            self._add("task", "S", parent=group)
            x = self._add("task", "X", parent=feature)
            t = self._add("task", "T", parent=feature)
            with transaction(self.conn):
                add_dependency(self.p, t, x, "main")
                add_dependency(self.p, x, group, "main")
            return (self._row(group), self._row(t),
                    f"dependency cycle: {group} -> {t} -> {x} -> {group}")

        def g_depends_on_x_x_depends_on_t():
            feature = self._add("feature", "F")
            group = self._add("task", "G", parent=feature)
            self._add("task", "S", parent=group)
            x = self._add("task", "X", parent=feature)
            t = self._add("task", "T", parent=feature)
            with transaction(self.conn):
                add_dependency(self.p, group, x, "main")
                add_dependency(self.p, x, t, "main")
            return (self._row(group), self._row(t),
                    f"dependency cycle: {t} -> {x} -> {t}")

        cases = {
            "T depends on X, X depends on G, then T moves under G": t_depends_on_x_x_depends_on_g,
            "G depends on X, X depends on T, then T moves under G": g_depends_on_x_x_depends_on_t,
        }
        for name, setup in cases.items():
            with self.subTest(name):
                parent_row, item, message = setup()
                with self.assertRaises(BoardError) as caught:
                    check(self.p, "task", parent_row, item)
                self.assertEqual(str(caught.exception), message)

    def test_a_move_is_checked_as_it_is_after_it(self):
        def t_no_longer_waits_for_x():
            feature = self._add("feature", "F")
            g1 = self._add("task", "G1", parent=feature)
            t = self._add("task", "T", parent=g1)
            g2 = self._add("task", "G2", parent=feature)
            self._add("task", "S2", parent=g2)
            x = self._add("task", "X", parent=feature)
            with transaction(self.conn):
                add_dependency(self.p, g1, x, "main")
                add_dependency(self.p, x, g2, "main")
            return (self._row(g2), self._row(t))

        def g1_directly_depends_on_g2():
            feature = self._add("feature", "F")
            g1 = self._add("task", "G1", parent=feature)
            t = self._add("task", "T", parent=g1)
            g2 = self._add("task", "G2", parent=feature)
            self._add("task", "S2", parent=g2)
            with transaction(self.conn):
                add_dependency(self.p, g1, g2, "main")
            return (self._row(g2), self._row(t))

        def g2_depends_on_g1():
            feature = self._add("feature", "F")
            g1 = self._add("task", "G1", parent=feature)
            t = self._add("task", "T", parent=g1)
            g2 = self._add("task", "G2", parent=feature)
            self._add("task", "S2", parent=g2)
            with transaction(self.conn):
                add_dependency(self.p, g2, g1, "main")
            return (self._row(g2), self._row(t))

        cases = {
            "T in G1, G1 depends on X, X depends on G2, then T moves under G2": t_no_longer_waits_for_x,
            "T in G1, G1 depends on G2, then T moves under G2": g1_directly_depends_on_g2,
            "T in G1, G2 depends on G1, then T moves under G2": g2_depends_on_g1,
        }
        for name, setup in cases.items():
            with self.subTest(name):
                parent_row, item = setup()
                check(self.p, "task", parent_row, item)

    def test_a_group_that_gave_its_work_away_can_be_split_again(self):
        for ran_again in (False, True):
            with self.subTest("G ran again" if ran_again else "G did not run again"):
                feature = self._add("feature", "F")
                group = self._add("task", "G", parent=feature)
                self._stage(group, "waiting", "todo")
                s1 = self._add("task", "S1", parent=group)
                s2 = self._add("task", "S2", parent=group)
                with transaction(self.conn):
                    self.conn.execute(
                        "INSERT INTO agent_runs(item_id, slot, created_at) VALUES (?, 'eng-1', '2000-01-01T00:00:00.000Z')",
                        (self._row(group)["id"],))
                    hand_over(self.p, group, s1, "split")
                if ran_again:
                    with transaction(self.conn):
                        self.conn.execute(
                            "INSERT INTO agent_runs(item_id, slot, created_at) VALUES (?, 'eng-1', '2099-01-01T00:00:00.000Z')",
                            (self._row(group)["id"],))
                    self._stage(group, "ready", "todo")
                self._set(s1, status="cancelled", reason="no")
                self._set(s2, status="cancelled", reason="no")
                message = (f"{group} has started work and waits to run again: "
                           "run it to its next stop, then add the sub-tasks")
                for way in ("add", "reopen"):
                    with self.subTest(way):
                        if ran_again:
                            with self.assertRaises(BoardError) as caught:
                                if way == "add":
                                    check(self.p, "task", self._row(group), None)
                                else:
                                    self._set(s1, status="todo")
                            self.assertEqual(str(caught.exception), message)
                        elif way == "add":
                            check(self.p, "task", self._row(group), None)
                        else:
                            self._set(s1, status="todo")
                            self.assertEqual(self._row(s1)["status"], "todo")
