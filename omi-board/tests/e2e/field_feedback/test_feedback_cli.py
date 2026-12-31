"""feedback: read, plan, join and dismiss reports of framework gaps."""
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json

from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

BODY = ("## What happened\n\nIt broke.\n\n## Expected\n\nIt works.\n\n## Framework\n\nomi-board 0.1\n\n"
        "## Reproduce\n\n1. Run.\n")
OCCURRENCES = "\n## Occurrences\n\n- 2026-12-09 minibox omi-board 0.1\n- 2026-12-11 other omi-board 0.1\n"


class FeedbackCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _add(self, title="gate ignores verify paths", *, plugin="omi-squad", body=BODY, blocked=False,
             status="open", reason=None):
        conn = open_board(self.root)
        try:
            with transaction(conn):
                reports = SqliteReports(conn)
                key = reports.add("bug", plugin, title, body, blocked)
                if status != "open" or reason is not None:
                    fields = {}
                    if status != "open":
                        fields["status"] = status
                    if reason is not None:
                        fields["reason"] = reason
                    reports.update(key, **fields)
                return key
        finally:
            conn.close()

    def _cli(self, *args):
        return run_cli(self.root, "feedback", *args)

    def _json(self, *args):
        return run_cli_json(self.root, "feedback", *args)

    def test_list_empty_prints_no_feedback(self):
        self.assertEqual(self._cli("list"), (0, "(no feedback)\n", ""))
        self.assertEqual(self._json("list"), [])

    def test_list_columns_filters_and_json(self):
        first = self._add("gate ignores verify paths", body=BODY + OCCURRENCES)
        second = self._add("a page for feedback", plugin="omi-board")
        done = self._add("another gate problem", status="done")
        dismissed = self._add("not a bug", status="dismissed", reason="not ours")
        code, out, err = self._cli("list")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            "KEY   KIND  STATUS     PLUGIN     SEEN  FIXES  TITLE",
            f"{first}  bug   new        omi-squad  2     -      gate ignores verify paths",
            f"{second}  bug   new        omi-board  0     -      a page for feedback",
            f"{done}  bug   done       omi-squad  0     -      another gate problem",
            f"{dismissed}  bug   dismissed  omi-squad  0     -      not a bug",
        ])
        rows = self._json("list")
        self.assertEqual([r["key"] for r in rows], [first, second, done, dismissed])
        self.assertEqual([r["seen"] for r in rows], [2, 0, 0, 0])
        self.assertEqual([r["key"] for r in self._json("list", "--status", "new")], [first, second])
        self.assertEqual([r["key"] for r in self._json("list", "--status", "open")], [first, second])
        self.assertEqual([r["key"] for r in self._json("list", "--status", "done")], [done])
        self.assertEqual([r["key"] for r in self._json("list", "--status", "dismissed")], [dismissed])
        self.assertEqual([r["key"] for r in self._json("list", "--plugin", "omi-board")], [second])
        self.assertEqual([r["key"] for r in self._json("list", "--status", "new", "--plugin", "omi-board")], [second])
        self.assertEqual(self._cli("list", "--status", "planned"), (0, "(no feedback)\n", ""))

    def test_list_with_a_wrong_status_exits_1(self):
        code, out, err = self._cli("list", "--status", "closed")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "omi-board: status 'closed' must be new|planned|done|dismissed|open\n")

    def test_show_prints_the_fields_then_the_times_seen_then_the_body(self):
        key = self._add(body=BODY + OCCURRENCES, blocked=True)
        code, out, err = self._cli("show", key)
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[:8], [
            f"key: {key}", "kind: bug", "status: new", "plugin: omi-squad",
            "title: gate ignores verify paths", "blocked: True", "reason: None", "same_as: None",
        ])
        self.assertIn("seen: 2", lines[:12])
        self.assertLess(lines.index("seen: 2"), lines.index("## What happened"))
        self.assertTrue(out.endswith(BODY + OCCURRENCES + "\n"))
        data = self._json("show", key)
        self.assertEqual(data["seen"], 2)
        self.assertEqual(data["key"], key)
        self.assertEqual(data["blocked"], True)

    def test_plan_adds_a_hand_fix(self):
        run_cli(self.root, "add", "task", "Fix the gate")
        key = self._add()
        self.assertEqual(self._cli("plan", key, "--item", "OMI-1"), (0, f"{key}: planned in OMI-1\n", ""))
        self.assertEqual(self._json("list", "--status", "planned")[0]["fixes"], ["OMI-1"])
        self.assertEqual(self._json("show", key)["fixes"], ["OMI-1"])

    def test_plan_with_an_unknown_item_exits_1(self):
        key = self._add()
        self.assertEqual(self._cli("plan", key, "--item", "OMI-9"),
                         (1, "", "omi-board: unknown item OMI-9\n"))
        self.assertEqual(self._json("show", key)["fixes"], [])

    def test_plan_with_a_cancelled_item_exits_1_and_stores_no_fix(self):
        run_cli(self.root, "add", "task", "Fix the gate")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "no")
        key = self._add()
        self.assertEqual(self._cli("plan", key, "--item", "OMI-1"),
                         (1, "", "omi-board: OMI-1 is cancelled\n"))
        self.assertEqual(self._json("show", key)["fixes"], [])
        self.assertEqual(self._json("show", key)["status"], "new")

    def test_plan_with_a_done_item_prints_the_real_status(self):
        run_cli(self.root, "add", "task", "Fix the gate")
        run_cli(self.root, "move", "OMI-1", "--status", "done")
        key = self._add()
        self.assertEqual(self._cli("plan", key, "--item", "OMI-1"), (0, f"{key}: done in OMI-1\n", ""))
        self.assertEqual(self._json("show", key)["status"], "done")

        run_cli(self.root, "add", "task", "Still open")
        second = self._add("second problem")
        self.assertEqual(self._cli("plan", second, "--item", "OMI-2"),
                         (0, f"{second}: planned in OMI-2\n", ""))
        self.assertEqual(self._cli("plan", second, "--item", "OMI-1"), (0, f"{second}: planned in OMI-1\n", ""))
        self.assertEqual(self._json("show", second)["fixes"], ["OMI-1", "OMI-2"])
        self.assertEqual(self._json("show", second)["status"], "planned")

    def test_same_transfers_the_fixes_with_their_origin(self):
        run_cli(self.root, "add", "task", "Fix item")
        first = self._add("first")
        second = self._add("second")
        self.assertEqual(self._cli("plan", first, "--item", "OMI-1"), (0, f"{first}: planned in OMI-1\n", ""))
        self.assertEqual(self._cli("same", first, second), (0, f"{first}: same as {second}\n", ""))
        rows = {r["key"]: r for r in self._json("list")}
        self.assertEqual((rows[first]["status"], rows[second]["status"], rows[second]["fixes"]),
                         ("dismissed", "planned", ["OMI-1"]))
        conn = open_board(self.root)
        try:
            origins = conn.execute(
                "SELECT i.key, f.origin FROM feedback_fixes f JOIN feedback_reports r ON r.id=f.report_id"
                " JOIN items i ON i.id=f.item_id WHERE r.key=?", (second,)).fetchall()
        finally:
            conn.close()
        self.assertEqual([(r["key"], r["origin"]) for r in origins], [("OMI-1", "hand")])

    def test_same_keeps_a_fix_the_target_already_has_once(self):
        run_cli(self.root, "add", "task", "Fix item")
        first = self._add("first")
        second = self._add("second")
        self.assertEqual(self._cli("plan", first, "--item", "OMI-1"), (0, f"{first}: planned in OMI-1\n", ""))
        self.assertEqual(self._cli("plan", second, "--item", "OMI-1"), (0, f"{second}: planned in OMI-1\n", ""))
        self.assertEqual(self._cli("same", first, second), (0, f"{first}: same as {second}\n", ""))
        self.assertEqual(self._json("show", second)["fixes"], ["OMI-1"])
        self.assertEqual(self._json("show", second)["status"], "planned")

    def test_dismiss_stores_the_reason(self):
        key = self._add()
        self.assertEqual(self._cli("dismiss", key, "--reason", "not ours"), (0, f"{key}: dismissed\n", ""))
        self.assertEqual(self._json("list", "--status", "dismissed")[0]["reason"], "not ours")

    def test_same_joins_the_two_reports_in_date_order(self):
        first = self._add("gate ignores verify paths", body=BODY + OCCURRENCES, blocked=True)
        second = self._add("another gate problem",
                           body=BODY + "\n## Occurrences\n\n- 2026-12-10 middle omi-board 0.1\n")
        self.assertEqual(self._cli("same", first, second), (0, f"{first}: same as {second}\n", ""))
        rows = {r["key"]: r for r in self._json("list")}
        self.assertEqual((rows[first]["status"], rows[first]["reason"], rows[first]["same_as"]),
                         ("dismissed", f"same as {second}", second))
        self.assertEqual(rows[second]["seen"], 3)
        self.assertEqual(rows[second]["blocked"], True)
        self.assertEqual([l for l in rows[second]["body"].splitlines() if l.startswith("- ")], [
            "- 2026-12-10 middle omi-board 0.1",
            "- 2026-12-09 minibox omi-board 0.1",
            "- 2026-12-11 other omi-board 0.1",
        ])

    def test_plan_dismiss_and_same_on_a_done_report_exit_1(self):
        key = self._add(status="done")
        other = self._add("other")
        for args in (("plan", key, "--item", "OMI-1"), ("dismiss", key, "--reason", "because"),
                     ("same", key, other)):
            with self.subTest(args=args):
                self.assertEqual(self._cli(*args), (1, "", f"omi-board: {key} is already done\n"))

    def test_plan_dismiss_and_same_on_a_dismissed_report_exit_1(self):
        key = self._add(status="dismissed", reason="not ours")
        other = self._add("other")
        for args in (("plan", key, "--item", "OMI-1"), ("dismiss", key, "--reason", "because"),
                     ("same", key, other)):
            with self.subTest(args=args):
                self.assertEqual(self._cli(*args), (1, "", f"omi-board: {key} is already dismissed\n"))

    def test_dismiss_with_an_empty_reason_exits_1(self):
        key = self._add()
        self.assertEqual(self._cli("dismiss", key, "--reason", "  "), (1, "", "omi-board: dismiss needs a reason\n"))
        self.assertEqual(self._json("show", key)["status"], "new")

    def test_same_with_itself_exits_1(self):
        key = self._add()
        self.assertEqual(self._cli("same", key, key), (1, "", f"omi-board: {key} cannot be the same as itself\n"))

    def test_plan_with_a_moved_item_exits_1_and_stores_no_fix(self):
        key = self._add()
        run_cli(self.root, "add", "task", "A")
        self.assertEqual(self._cli("adopt", "OMI-1"), (0, "OMI-1 is now FB-2\n", ""))
        self.assertEqual(self._cli("plan", key, "--item", "OMI-1"),
                         (1, "", "omi-board: OMI-1 is now FB-2\n"))
        self.assertEqual(self._json("show", key)["fixes"], [])
        self.assertEqual(self._json("show", key)["status"], "new")

    def test_adopt_overrides_kind_and_plugin(self):
        run_cli(self.root, "add", "chore", "omi-board: list fails")
        self.assertEqual(self._cli("adopt", "OMI-1", "--kind", "change", "--plugin", "omi-squad"),
                         (0, "OMI-1 is now FB-1\n", ""))
        data = self._json("show", "FB-1")
        self.assertEqual((data["kind"], data["plugin"], data["title"], data["former_item"]),
                         ("change", "omi-squad", "list fails", "OMI-1"))

    def test_adopt_with_an_unknown_kind_exits_1(self):
        run_cli(self.root, "add", "task", "A")
        code, out, err = self._cli("adopt", "OMI-1", "--kind", "story")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("invalid choice: 'story'", err)
        self.assertEqual(self._json("list"), [])

    def test_adopt_refusals_exit_1(self):
        run_cli(self.root, "add", "task", "A")
        run_cli(self.root, "add", "task", "B")
        run_cli(self.root, "depend", "OMI-2", "OMI-1")
        self.assertEqual(self._cli("adopt", "OMI-1"),
                         (1, "", "omi-board: OMI-1: OMI-2 depends on it\n"))
        run_cli(self.root, "depend", "OMI-2", "OMI-1", "--remove")
        run_cli(self.root, "add", "task", "C", "--parent", "OMI-1")
        self.assertEqual(self._cli("adopt", "OMI-1"),
                         (1, "", "omi-board: OMI-1 has children: it stays an item\n"))
        run_cli(self.root, "move", "OMI-3", "--status", "cancelled", "--reason", "dropped")
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.execute("INSERT INTO agent_runs(item_id) VALUES (?)", (1,))
        finally:
            conn.close()
        self.assertEqual(self._cli("adopt", "OMI-1"),
                         (1, "", "omi-board: OMI-1 has agent runs: it stays an item\n"))
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.execute("DELETE FROM agent_runs WHERE item_id=1")
                conn.execute("UPDATE items SET plan_path='plan.md', plan_task_number=1 WHERE key='OMI-1'")
        finally:
            conn.close()
        self.assertEqual(self._cli("adopt", "OMI-1"),
                         (1, "", "omi-board: OMI-1 belongs to a plan\n"))
        conn = open_board(self.root)
        try:
            with transaction(conn):
                conn.execute("UPDATE items SET plan_path=NULL, plan_task_number=NULL WHERE key='OMI-1'")
        finally:
            conn.close()
        self.assertEqual(self._cli("adopt", "OMI-3"), (0, "OMI-3 is now FB-1\n", ""))
        self.assertEqual(self._cli("adopt", "OMI-1"), (0, "OMI-1 is now FB-2\n", ""))
        self.assertEqual(self._cli("adopt", "OMI-1"),
                         (1, "", "omi-board: OMI-1 is already FB-2\n"))

    def test_same_onto_a_dismissed_report_exits_1(self):
        first = self._add()
        second = self._add("other", status="dismissed", reason="not ours")
        self.assertEqual(self._cli("same", first, second), (1, "", f"omi-board: {second} is already dismissed\n"))
        self.assertEqual(self._json("show", first)["status"], "new")


if __name__ == "__main__":
    unittest.main()
