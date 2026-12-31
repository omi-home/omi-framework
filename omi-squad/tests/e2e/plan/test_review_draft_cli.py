"""review-draft end to end: script checks, reviewer findings, answers and approval through run_cli."""
import json
import tempfile
import unittest
from pathlib import Path

from fake_board import run_board
from fake_squad import FakeSquad, result_json
from helpers import commit, run_cli

PLAN = "docs/plans/draft.md"
REPO = "sandbox/api"
FINDING = "plan.md:L5: risk: a caller in b.go is in no Files"
LIST_HEAD = ("1 to answer in a file, one line each: "
             "'<number>: fixed' or '<number>: rejected: <reason>'")
WARNING = "warning: architecture rules off: layers, flat files and mirrored tests are not checked (skills.architecture)"
TEXT = """# Draft plan

**Goal:** change mod.

---

### Task 1: Change mod

**Depends:** none · **Risk:** medium

**Files:**
- Modify: `pkg/mod.py`
- Test: `tests/test_mod.py`

- [ ] **Step 1: Write the failing test.**

"""


class ReviewDraftCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        self.board = self.fake.board
        commit(self.fake.host, {
            "pkg/mod.py": "def f():\n    return 1\n",
            "pkg/other.py": "def g():\n    return 2\n",
            "pkg/third.py": "def h():\n    return 3\n",
            "pkg/fourth.py": "def i():\n    return 4\n",
            "tests/test_mod.py": "import pkg.mod\n",
        }, "feat: module and its test")
        (self.fake.root / PLAN).write_text(TEXT, encoding="utf-8")
        self.board.call("import-plan", PLAN, "--repo", REPO)
        self.answers = self.fake.tmp / "answers.md"
        self.answers.write_text("1: fixed\n", encoding="utf-8")

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def review(self, *extra):
        return run_cli(self.fake.root, "review-draft", PLAN, "--repo", REPO, *extra)

    def runs(self):
        return self.board.call("agent-run", "list")["runs"]

    def approve(self):
        return run_board(["--root", str(self.fake.root), "doc", "approve", PLAN, "--json"])

    def test_a_test_missing_from_files_stops_before_any_agent(self):
        path = self.fake.root / PLAN
        path.write_text(TEXT.replace("- Test: `tests/test_mod.py`\n", ""), encoding="utf-8")
        code, out, err = self.review()
        self.assertEqual(code, 10, (out, err))
        self.assertEqual(out.strip(),
                         f"{WARNING}\n{PLAN} plan_check: Task 1: tests/test_mod.py uses pkg/mod.py: "
                         "add it to Files or mark it Unaffected")
        self.assertEqual(self.runs(), [])

    def test_the_image_is_ensured_and_a_finding_is_answered_then_clean_and_approved(self):
        self.fake.reviewer = self.fake.reviewer_writes(FINDING, "No findings.")
        code, out, err = self.review()
        self.assertEqual([()], self.fake.ups)
        self.assertEqual(code, 10, (out, err))
        self.assertEqual(out.strip(), "\n".join([
            WARNING, f"{PLAN} findings: {LIST_HEAD}",
            "1. plan.md:L5 risk: a caller in b.go is in no Files"]))
        result = self.approve()
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 review finding(s)", result.stderr)

        code, out, err = self.review("--answers", str(self.answers))
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(out.strip(), f"{WARNING}\n{PLAN} clean")
        result = self.approve()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_round_two_findings_answered_without_another_reviewer(self):
        self.fake.reviewer = self.fake.reviewer_writes(FINDING, FINDING)
        code, out, err = self.review()
        self.assertEqual(code, 10, (out, err))
        code, out, err = self.review("--answers", str(self.answers))
        self.assertEqual(code, 10, (out, err))
        self.assertEqual(out.strip(), "\n".join([
            WARNING, f"{PLAN} findings: {LIST_HEAD}",
            "1. plan.md:L5 risk: a caller in b.go is in no Files"]))
        code, out, err = self.review("--answers", str(self.answers))
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(out.strip(), f"{WARNING}\n{PLAN} reviewed: answered")
        self.assertEqual(len(self.runs()), 2)
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 2)
        result = self.approve()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_size_warnings_and_json(self):
        big = TEXT.replace("- Modify: `pkg/mod.py`\n", "".join(
            f"- Modify: `pkg/{name}.py`\n" for name in ("mod", "other", "third", "fourth", "mod2")))
        commit(self.fake.host, {"pkg/mod2.py": "def j():\n    return 5\n"}, "feat: fifth file")
        (self.fake.root / PLAN).write_text(big, encoding="utf-8")
        self.board.call("import-plan", PLAN, "--repo", REPO)
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        code, out, err = self.review("--json")
        self.assertEqual(code, 0, (out, err))
        data = json.loads(out)
        self.assertEqual(data["key"], PLAN)
        self.assertEqual(data["kind"], "clean")
        self.assertEqual(data["detail"], "")
        self.assertEqual(len(data["warnings"]), 2)
        self.assertIn("5 source files (limit 4)", data["warnings"][0])
        self.assertEqual(WARNING, f"warning: {data['warnings'][1]}")
        code, out, err = self.review()
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(out.strip(),
                         f"warning: {data['warnings'][0]}\n{WARNING}\n{PLAN} reviewed: clean")

    def test_design_folder_is_copied_over_an_older_copy(self):
        design = self.fake.root / "docs" / "design" / "mod"
        design.mkdir(parents=True)
        (design / "index.html").write_text("<h1>old</h1>\n", encoding="utf-8")
        (self.fake.root / PLAN).write_text(TEXT.replace(
            "**Depends:** none · **Risk:** medium\n",
            "**Depends:** none · **Risk:** medium\n**Design:** `docs/design/mod/index.html`\n"), encoding="utf-8")
        self.board.call("import-plan", PLAN, "--repo", REPO)
        self.fake.reviewer = self.fake.reviewer_writes(FINDING, "No findings.")
        code, out, err = self.review()
        self.assertEqual(code, 10, (out, err))
        key = next(i["key"] for i in self.board.call("list")
                   if i["title"] == f"Plan reviews of {REPO}")
        folder = self.fake.runs(key) / "design" / "mod"
        self.assertEqual((folder / "index.html").read_text(encoding="utf-8"), "<h1>old</h1>\n")
        (design / "index.html").write_text("<h1>new</h1>\n", encoding="utf-8")
        (folder / "old.txt").write_text("old\n", encoding="utf-8")
        code, out, err = self.review("--answers", str(self.answers))
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["index.html"])
        self.assertEqual((folder / "index.html").read_text(encoding="utf-8"), "<h1>new</h1>\n")

    def test_missing_design_folder_refused_and_lock_free(self):
        (self.fake.root / PLAN).write_text(TEXT.replace(
            "**Depends:** none · **Risk:** medium\n",
            "**Depends:** none · **Risk:** medium\n**Design:** `docs/design/none/index.html`\n"), encoding="utf-8")
        self.board.call("import-plan", PLAN, "--repo", REPO)
        for _ in range(2):
            code, _, err = self.review()
            self.assertEqual(code, 1, (code, err))
            self.assertIn("docs/design/none: no such design folder", err)
        self.assertEqual(self.runs(), [])

    def test_infra_reviewer_exit_3_records_nothing(self):
        self.fake.reviewer = lambda slot, argv, cwd: result_json(ok=False)
        code, out, err = self.review()
        self.assertEqual(code, 3, (out, err))
        self.assertIn(f"{PLAN} infra:", out)
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)
        shown = self.board.call("doc", "review-show", PLAN)
        self.assertEqual((shown["next"], shown["findings"]), ("review", []))

    def test_answers_file_with_bom_is_recorded(self):
        self.fake.reviewer = self.fake.reviewer_writes(FINDING, "No findings.")
        code, _, err = self.review()
        self.assertEqual(code, 10, (code, err))
        self.answers.write_text("\ufeff1: fixed\n", encoding="utf-8")
        code, out, err = self.review("--answers", str(self.answers))
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(out.strip(), f"{WARNING}\n{PLAN} clean")

    def test_missing_answers_file_and_plan_file(self):
        answer = self.fake.tmp / "gone.md"
        code, _, err = self.review("--answers", str(answer))
        self.assertEqual(code, 1)
        self.assertIn(f"{answer}: no such file", err)
        code, _, err = run_cli(self.fake.root, "review-draft", "docs/plans/gone.md", "--repo", REPO)
        self.assertEqual(code, 1)
        self.assertIn("docs/plans/gone.md: no such plan file", err)
        code, _, err = run_cli(self.fake.root, "review-draft", PLAN)
        self.assertEqual(code, 1)
        self.assertIn("--repo", err)


if __name__ == "__main__":
    unittest.main()
