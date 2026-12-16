"""Labels, links, dependencies and milestones via the CLI."""
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json


class Relations(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        for title in ("A", "B", "C"):
            run_cli(self.root, "add", "task", title)

    def tearDown(self):
        self._tmp.cleanup()

    def test_label_link_and_filters(self):
        run_cli(self.root, "label", "OMI-2", "ui")
        run_cli(self.root, "link", "OMI-2", "spec", "docs/specs/x.md")
        self.assertEqual([i["key"] for i in run_cli_json(self.root, "list", "--label", "ui")], ["OMI-2"])
        shown = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual(shown["labels"], ["ui"])
        self.assertEqual(shown["links"], [{"kind": "spec", "target": "docs/specs/x.md"}])
        self.assertEqual(run_cli(self.root, "link", "OMI-2", "wiki", "x")[0], 1)
        run_cli(self.root, "label", "OMI-2", "ui", "--remove")
        self.assertEqual(run_cli_json(self.root, "list", "--label", "ui"), [])
        fields = [(e["field"], e["old"], e["new"]) for e in run_cli_json(self.root, "history", "OMI-2")]
        self.assertIn(("label", None, "ui"), fields); self.assertIn(("label", "ui", None), fields)

    def test_dependency_cycle_refused(self):
        # Catches: two tasks waiting on each other forever in the squad pipeline.
        self.assertEqual(run_cli(self.root, "depend", "OMI-1", "OMI-2")[0], 0)
        self.assertEqual(run_cli(self.root, "depend", "OMI-2", "OMI-3")[0], 0)
        code, _, err = run_cli(self.root, "depend", "OMI-3", "OMI-1")
        self.assertEqual(code, 1); self.assertIn("dependency cycle: OMI-3 -> OMI-1 -> OMI-2 -> OMI-3", err)
        self.assertEqual(run_cli(self.root, "depend", "OMI-1", "OMI-1")[0], 1)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["depends_on"], ["OMI-2"])
        run_cli(self.root, "depend", "OMI-1", "OMI-2", "--remove")
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["depends_on"], [])

    def test_milestone_counts_cancelled_as_closed(self):
        # Catches: a milestone with only cancelled items never showing 0 open.
        run_cli(self.root, "milestone", "add", "v0.2.0")
        run_cli(self.root, "edit", "OMI-1", "--milestone", "v0.2.0")
        run_cli(self.root, "edit", "OMI-2", "--milestone", "v0.2.0")
        run_cli(self.root, "move", "OMI-1", "--status", "cancelled", "--reason", "dropped")
        (ms,) = [m for m in run_cli_json(self.root, "milestone", "list") if m["name"] == "v0.2.0"]
        self.assertEqual((ms["open_items"], ms["done_items"]), (1, 1))
        run_cli(self.root, "move", "OMI-2", "--stage", "done")
        (ms,) = [m for m in run_cli_json(self.root, "milestone", "list") if m["name"] == "v0.2.0"]
        self.assertEqual((ms["open_items"], ms["done_items"]), (0, 2))

    def test_milestone_counts_and_close(self):
        run_cli(self.root, "milestone", "add", "v0.1.0", "--due", "2026-12-31")
        run_cli(self.root, "edit", "OMI-1", "--milestone", "v0.1.0")
        run_cli(self.root, "edit", "OMI-2", "--milestone", "v0.1.0")
        run_cli(self.root, "move", "OMI-2", "--stage", "done")
        (ms,) = run_cli_json(self.root, "milestone", "list")
        self.assertEqual((ms["name"], ms["due_date"], ms["state"], ms["open_items"], ms["done_items"]),
                         ("v0.1.0", "2026-12-31", "open", 1, 1))
        self.assertEqual([i["key"] for i in run_cli_json(self.root, "list", "--milestone", "v0.1.0")], ["OMI-1", "OMI-2"])
        self.assertEqual(run_cli_json(self.root, "milestone", "close", "v0.1.0")["state"], "closed")
        self.assertEqual(run_cli(self.root, "milestone", "add", "v0.1.0")[0], 1)
        self.assertEqual(run_cli(self.root, "milestone", "add", "v2", "--due", "next week")[0], 1)
        run_cli(self.root, "edit", "OMI-1", "--milestone", "none")
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-1")["milestone"])


if __name__ == "__main__":
    unittest.main()
