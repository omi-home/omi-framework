"""Findings that do not block a merge. Fixture plan with b.py renamed to api/x.go, repo sandbox/api:
OMI-1 feature, OMI-2 Alpha (a.py, api/x.go), OMI-3 Beta (api/x.go), OMI-4 Gamma (c.py)."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_root, run_cli, run_cli_json
from omi_board.shared.domain.errors import BoardError

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "plan.md"


class Findings(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        plan = self.root / "plan.md"
        plan.write_text(FIXTURE.read_text(encoding="utf-8").replace("`b.py`", "`api/x.go`"), encoding="utf-8")
        run_cli(self.root, "import-plan", str(plan), "--repo", "sandbox/api")

    def tearDown(self):
        self._tmp.cleanup()

    def add(self, file, severity, line="1"):
        return run_cli_json(self.root, "finding", "add", "--item", "OMI-2", "--file", file, "--line", line,
                            "--severity", severity, "--text", f"{severity} in {file}")["keys"][0]

    def test_add_from_quick_review_lines(self):
        deferred = self.root / "deferred.md"
        deferred.write_text("- `api/x.go:L42: 🔵 nit: name too short. Rename to orderCount.`\n"
                            "api/y.go:L10-12: 🟡 risk: no retry on 429. Wrap in withBackoff(3).\n"
                            "some prose line\n", encoding="utf-8")
        keys = run_cli_json(self.root, "finding", "add", "--item", "OMI-2", "--from", str(deferred))["keys"]
        self.assertEqual(keys, ["F-1", "F-2"])
        f2 = run_cli_json(self.root, "finding", "show", "F-2")
        self.assertEqual((f2["file"], f2["line_start"], f2["line_end"], f2["severity"], f2["repo"], f2["found_in"]),
                         ("api/y.go", 10, 12, "risk", "sandbox/api", "OMI-2"))
        self.assertEqual(f2["text"], "no retry on 429. Wrap in withBackoff(3).")

    def test_match_only_own_files_and_cap(self):         # Review Focus 4
        # OMI-3 files: api/x.go. Findings: 4 nits + 1 risk on api/x.go, 1 bug on api/x.go, 1 nit on api/z.go.
        nits = [self.add("api/x.go", "nit") for _ in range(4)]
        self.risk_key = self.add("api/x.go", "risk")
        self.bug_key = self.add("api/x.go", "bug")
        self.q_key = self.add("api/x.go", "q")
        self.other_file_key = self.add("api/z.go", "nit")
        got = [f["key"] for f in run_cli_json(self.root, "finding", "match", "OMI-3")]
        self.assertEqual(got, nits[:3])                  # only nits, oldest first
        self.assertNotIn(self.risk_key, got)
        self.assertNotIn(self.bug_key, got); self.assertNotIn(self.q_key, got); self.assertNotIn(self.other_file_key, got)
        run_cli(self.root, "edit", "OMI-3", "--repo", "web")      # same path, other repo: not its file
        self.assertEqual(run_cli_json(self.root, "finding", "match", "OMI-3"), [])

    def test_match_skips_finding_marked_outside_files(self):
        # Catches: a nit whose fix needs a file outside the task's Files being attached by itself,
        # so the engineer makes a change the scope check then rejects.
        plain = self.add("api/x.go", "nit")
        marked = run_cli_json(self.root, "finding", "add", "--item", "OMI-2", "--file", "api/x.go", "--line", "1",
                              "--severity", "nit",
                              "--text", "nit in api/x.go. outside Files: x/slots.py")["keys"][0]
        got = [f["key"] for f in run_cli_json(self.root, "finding", "match", "OMI-3")]
        self.assertEqual(got, [plain])
        self.assertNotIn(marked, got)

    def test_lifecycle(self):
        self.add("api/x.go", "nit"); self.add("api/x.go", "risk")
        run_cli(self.root, "finding", "plan", "F-1", "F-2", "--item", "OMI-3")
        self.assertEqual(run_cli(self.root, "finding", "plan", "F-1", "--item", "OMI-4")[0], 1)   # not open
        run_cli(self.root, "finding", "release", "F-2")
        self.assertEqual(run_cli_json(self.root, "finding", "resolve", "--item", "OMI-3")["keys"], ["F-1"])
        f1 = run_cli_json(self.root, "finding", "show", "F-1")
        self.assertEqual((f1["status"], f1["fixed_by"]), ("fixed", "OMI-3"))
        self.assertEqual(run_cli_json(self.root, "finding", "show", "F-2")["status"], "open")
        run_cli(self.root, "finding", "dismiss", "F-2", "--reason", "by design")
        self.assertEqual(run_cli_json(self.root, "finding", "show", "F-2")["reason"], "by design")
        self.assertEqual([f["key"] for f in run_cli_json(self.root, "finding", "list", "--status", "open")], [])
        self.assertEqual(run_cli(self.root, "finding", "dismiss", "F-1", "--reason", "x")[0], 1)    # already fixed

    def test_release_by_item(self):
        self.add("api/x.go", "nit"); self.add("api/x.go", "nit")
        run_cli(self.root, "finding", "plan", "F-1", "F-2", "--item", "OMI-3")
        self.assertEqual(run_cli_json(self.root, "finding", "release", "--item", "OMI-3")["keys"], ["F-1", "F-2"])
        self.assertEqual([f["key"] for f in run_cli_json(self.root, "finding", "list", "--status", "open",
                                                         "--file", "api/x.go")], ["F-1", "F-2"])

    def test_release_outside_marks_finding_and_refused_with_item(self):
        # Catches: `finding release --outside PATH` reopening a finding without the `outside Files:`
        # marker, or silently accepting --outside with --item (where the path applies to many keys).
        self.add("api/x.go", "nit")
        run_cli(self.root, "finding", "plan", "F-1", "--item", "OMI-3")
        code, _, err = run_cli(self.root, "finding", "release", "--item", "OMI-3",
                               "--outside", "omi-squad/x.py")
        self.assertEqual(code, 1)
        self.assertIn("finding release --outside takes finding keys", err)
        run_cli(self.root, "finding", "release", "F-1", "--outside", "omi-squad/x.py")
        f1 = run_cli_json(self.root, "finding", "show", "F-1")
        self.assertEqual(f1["status"], "open")
        self.assertTrue(f1["text"].endswith(" outside Files: omi-squad/x.py"), f1["text"])
        # A second release must not add the marker twice, and match must never attach it.
        run_cli(self.root, "finding", "plan", "F-1", "--item", "OMI-3")
        run_cli(self.root, "finding", "release", "F-1", "--outside", "omi-squad/x.py")
        f1 = run_cli_json(self.root, "finding", "show", "F-1")
        self.assertEqual(f1["text"].count("outside Files:"), 1)
        self.assertEqual(run_cli_json(self.root, "finding", "match", "OMI-3"), [])

    def test_quick_line_without_file_needs_default(self):
        deferred = self.root / "deferred.md"
        deferred.write_text("L5: nit: x. y.\n", encoding="utf-8")
        code, _, err = run_cli(self.root, "finding", "add", "--item", "OMI-2", "--from", str(deferred))
        self.assertEqual(code, 1); self.assertIn("L5: nit: x. y.", err)
        keys = run_cli_json(self.root, "finding", "add", "--item", "OMI-2", "--from", str(deferred), "--file", "api/x.go")["keys"]
        self.assertEqual(run_cli_json(self.root, "finding", "show", keys[0])["file"], "api/x.go")


if __name__ == "__main__":
    unittest.main()
