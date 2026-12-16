"""omi_board.views.adapters.sqlite_views: the view reads (stage events, today's cost, findings count, documents)."""
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.views.adapters.sqlite_views import SqliteViews


class SqliteViewsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.key = run_cli_json(self.root, "add", "task", "Build it", "--parent", "OMI-1")["key"]
        run_cli(self.root, "move", self.key, "--stage", "running")
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "eng-1", "--outcome", "pass", "--cost", "0.31")
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "eng-2", "--outcome", "running")
        run_cli(self.root, "finding", "add", "--item", self.key, "--file", "a.py", "--line", "3",
                "--severity", "nit", "--text", "x")
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/specs/shop.md").write_text("# Shop\n", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        self.conn = open_board(self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_views_reads_match_the_snapshot_helpers(self):
        # Catches: the SQLite view reads dropping rows the snapshot assembled by hand (cost, events, counts).
        repo = SqliteViews(self.conn)
        key = self.key
        item_id = self.conn.execute("SELECT id FROM items WHERE key=?", (key,)).fetchone()[0]
        stage_events = repo.stage_events()
        stage_rows = stage_events[item_id]
        self.assertEqual([r["new_value"] for r in stage_rows], ["running"])
        events = repo.recent_events(30)
        self.assertEqual(events[0]["key"], key)
        self.assertEqual(set(events[0]), {"key", "at", "actor", "field", "old", "new"})
        self.assertEqual(events[0]["new"], "F-1 open")
        today = self.conn.execute("SELECT substr(created_at,1,10) FROM agent_runs ORDER BY id LIMIT 1").fetchone()[0]
        self.assertEqual(repo.today_cost_usd(today), 0.31)
        self.assertEqual(repo.open_findings_count(item_id), 1)
        self.assertEqual(repo.open_findings_count(item_id, "bogus"), 1)
        times = repo.finding_created_at()
        self.assertEqual(list(times), ["F-1"])
        self.assertEqual(repo.project_name(), self.root.name)
        self.assertEqual(repo.document_status("docs/specs/shop.md"), "draft")
        self.assertIsNone(repo.document_status("docs/specs/none.md"))



if __name__ == "__main__":
    unittest.main()
