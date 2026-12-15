"""omi_board.plan_import: parse a plan, import it as a feature + tasks, re-import without losing board state."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import make_root, run_cli, run_cli_json
from omi_board.plan_import import parse_plan
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE = FIXTURES / "plan.md"


class ParsePlan(unittest.TestCase):
    def test_parse_fixture(self):
        plan = parse_plan(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual((plan["title"], plan["goal"], plan["spec"]),
                         ("Shop", "Sell things online.", "`docs/specs/shop.md`, section 2."))
        beta = plan["tasks"][1]
        # Catches: metadata or files read from a fenced example inside the task.
        self.assertEqual((beta["number"], beta["title"], beta["files"], beta["depends"], beta["risk"]),
                         (2, "Beta", [("modify", "b.py")], [1], "high"))
        self.assertEqual(plan["tasks"][2]["design"], "docs/design/orders/list.html")

    def test_files_bullet_stops_at_sentence_end(self):
        # Catches (0.1.0 bug): prose after the paths (`setUp` in the C0 plan, Task 4) stored as a file and locked.
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Create: `a/x.py`, `Dockerfile` (title `# T`; `**Design:** \\`d/l.html\\``). Later tasks"
                " (Tasks 5, 7) import this plan in `setUp`: OMI-1 feature.\n"
                "- Modify: `b.py:12-40` (keep `run`), `c/y.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"],
                         [("create", "a/x.py"), ("create", "Dockerfile"), ("modify", "b.py"), ("modify", "c/y.py")])

    def test_parse_plan_on_real_plan(self):
        plan = parse_plan((FIXTURES / "real-plan.md").read_text(encoding="utf-8"))
        self.assertEqual(len(plan["tasks"]), 7)
        t4, t5, t6 = plan["tasks"][3], plan["tasks"][4], plan["tasks"][5]
        self.assertEqual((t4["risk"], t4["depends"]), ("high", [1, 2]))
        self.assertEqual(t5["depends"], [])                     # the template line in its code block is not read
        self.assertEqual(t6["depends"], [1, 2, 3, 4, 5])        # "Task 1–5"
        paths = [p for _, p in t6["files"]]
        # Catches: backtick text inside "(...)" taken as a file, or a ":82,99" line suffix kept.
        self.assertIn("scripts/omi_db_docs.py", paths); self.assertIn("skills/setup/references/config.md", paths)
        self.assertNotIn(".omi/omi-setting.json", paths)


def workspace(tmp, *repos):
    """A workspace root whose `skills.apps` are the given folders, each a git repo."""
    for repo in repos:
        (Path(tmp) / repo).mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(Path(tmp) / repo)], check=True)
    return make_root(tmp, {"skills": {"apps": [{"path": repo} for repo in repos]}})


class ImportPlan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = workspace(self._tmp.name, "sandbox/api")
        self.plan = self.root / "docs/plans/shop.md"
        self.plan.parent.mkdir(parents=True)
        shutil.copy(FIXTURE, self.plan)

    def tearDown(self):
        self._tmp.cleanup()

    def test_import_syncs_plan_spec_and_design(self):
        # Catches: import-plan linking documents it never snapshots, or adding a version on an unchanged re-import.
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/specs/shop.md").write_text("# Shop\n", encoding="utf-8")
        (self.root / "docs/design/orders").mkdir(parents=True)
        (self.root / "docs/design/orders/list.html").write_text("<p>x</p>", encoding="utf-8")
        out = run_cli_json(self.root, "import-plan", str(self.plan))
        self.assertEqual(out["documents"]["added"],
                         ["docs/plans/shop.md", "docs/specs/shop.md", "docs/design/orders"])
        again = run_cli_json(self.root, "import-plan", str(self.plan))
        self.assertEqual(again["documents"], {"added": [], "versioned": [], "missing": []})

    def test_import_creates_items_with_files_deps_risk(self):
        out = run_cli_json(self.root, "import-plan", str(FIXTURE), "--repo", "sandbox/api")
        self.assertEqual(out["feature"], "OMI-1"); self.assertEqual(out["created"], ["OMI-1", "OMI-2", "OMI-3", "OMI-4"])
        t2 = run_cli_json(self.root, "show", "OMI-3")
        self.assertEqual((t2["parent"], t2["risk"], t2["repo"]), ("OMI-1", "high", "sandbox/api"))
        self.assertEqual(t2["depends_on"], ["OMI-2"])
        self.assertEqual(t2["files"], [{"action": "modify", "path": "b.py"}])
        t3 = run_cli_json(self.root, "show", "OMI-4")
        self.assertIn({"kind": "design", "target": "docs/design/orders/list.html"}, t3["links"])
        self.assertEqual([i["key"] for i in run_cli_json(self.root, "list", "--label", "ui")], ["OMI-4"])
        feature = run_cli_json(self.root, "show", "OMI-1")
        self.assertEqual((feature["kind"], feature["title"]), ("feature", "Shop"))
        self.assertIn({"kind": "spec", "target": "docs/specs/shop.md"}, feature["links"])

    def test_shared_file_adds_dependency(self):
        # Catches: two tasks editing one file dispatched in parallel because the plan forgot Depends.
        self.plan.write_text(FIXTURE.read_text(encoding="utf-8").replace("Create: `c.py`", "Create: `c.py`\n- Modify: `a.py`"),
                             encoding="utf-8")
        run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(run_cli_json(self.root, "show", "OMI-4")["depends_on"], ["OMI-2"])
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["depends_on"], ["OMI-2"])   # explicit + shared b.py, once

    def test_reimport_updates_only(self):               # Review Focus 2
        run_cli(self.root, "import-plan", str(self.plan))
        run_cli(self.root, "move", "OMI-2", "--stage", "running")
        run_cli(self.root, "add", "bug", "Outside the plan")
        run_cli(self.root, "depend", "OMI-4", "OMI-5")     # to an item outside the plan: must survive
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace("Task 1: Alpha", "Task 1: Alpha two")
                             .replace("`a.py`", "`a2.py`").replace("**Design:** `docs/design/orders/list.html`\n", ""),
                             encoding="utf-8")
        out = run_cli_json(self.root, "import-plan", str(self.plan))
        self.assertEqual(out["created"], []); self.assertIn("OMI-2", out["updated"]); self.assertNotIn("OMI-3", out["updated"])
        t1 = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual((t1["title"], t1["stage"]), ("Alpha two", "running"))
        self.assertEqual([f["path"] for f in t1["files"]], ["a2.py", "b.py"])
        t3 = run_cli_json(self.root, "show", "OMI-4")
        self.assertEqual((t3["labels"], t3["depends_on"]), ([], ["OMI-5"]))
        self.assertNotIn("design", [link["kind"] for link in t3["links"]])
        self.assertEqual(len(list((self.root / ".omi/board/backups").glob("*.db"))), 1)

    def test_import_reads_level(self):
        # Catches: the Level part of the header line ignored, or kept after the plan drops it.
        text = self.plan.read_text(encoding="utf-8")
        self.plan.write_text(text.replace("**Depends:** none · **Risk:** low\n",
                                          "**Depends:** none · **Risk:** low · **Level:** high\n", 1), encoding="utf-8")
        run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["level"], "high")
        self.plan.write_text(text, encoding="utf-8")
        run_cli(self.root, "import-plan", str(self.plan))
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-2")["level"])

    def test_import_bad_level(self):
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace(
            "**Depends:** none · **Risk:** low\n", "**Depends:** none · **Risk:** low · **Level:** huge\n", 1),
            encoding="utf-8")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1)
        self.assertIn("Task 1: level 'huge' must be low, medium or high", err)

    def test_level_below_risk_needs_a_reason(self):
        # Catches: a low engineer handed a risky task with no written decision.
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace(
            "**Depends:** none · **Risk:** low\n", "**Depends:** none · **Risk:** high · **Level:** low\n", 1),
            encoding="utf-8")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1)
        self.assertIn("docs/plans/shop.md: Task 1: Level low is below Risk high: raise it or give the reason,"
                      " e.g. **Level:** low (cherry-pick only)", err)
        self.assertEqual(run_cli_json(self.root, "list"), [])        # all or nothing

    def test_level_below_risk_with_reason_imports_low(self):
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace(
            "**Depends:** none · **Risk:** low\n", "**Depends:** none · **Risk:** high · **Level:** low (cherry-pick only)\n", 1),
            encoding="utf-8")
        self.assertEqual(run_cli(self.root, "import-plan", str(self.plan))[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["level"], "low")

    def test_level_equal_to_risk_and_no_level_import_as_today(self):
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace(
            "**Depends:** none · **Risk:** low\n", "**Depends:** none · **Risk:** medium · **Level:** medium\n", 1),
            encoding="utf-8")
        self.assertEqual(run_cli(self.root, "import-plan", str(self.plan))[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["level"], "medium")
        self.assertEqual(run_cli(self.root, "import-plan", str(self.plan))[0], 0)   # no Level: as today
        self.assertIsNone(run_cli_json(self.root, "show", "OMI-3")["level"])

    def test_import_reads_risk_medium(self):
        # Catches: the parser refusing medium, the value the plan skill now writes for shared-code changes.
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace(
            "**Depends:** none · **Risk:** low\n", "**Depends:** none · **Risk:** medium\n", 1), encoding="utf-8")
        self.assertEqual(run_cli(self.root, "import-plan", str(self.plan))[0], 0)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-2")["risk"], "medium")

    def test_import_bad_risk(self):
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace(
            "**Depends:** none · **Risk:** low\n", "**Depends:** none · **Risk:** extreme\n", 1), encoding="utf-8")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1)
        self.assertIn("Task 1: risk 'extreme' must be low, medium or high", err)

    def test_task_removed_from_plan_is_reported_missing(self):
        run_cli(self.root, "import-plan", str(self.plan))
        text = self.plan.read_text(encoding="utf-8")
        self.plan.write_text(text[:text.index("### Task 3:")], encoding="utf-8")
        self.assertEqual(run_cli_json(self.root, "import-plan", str(self.plan))["missing"], [3])

    def test_dependency_on_task_removed_from_plan_is_dropped(self):
        # Catches (review 1): a task kept waiting forever on a task the plan no longer has.
        run_cli(self.root, "import-plan", str(self.plan))
        text = self.plan.read_text(encoding="utf-8")
        text = text[:text.index("### Task 1:")] + text[text.index("### Task 2:"):].replace("**Depends:** Task 1", "**Depends:** none")
        self.plan.write_text(text, encoding="utf-8")
        out = run_cli_json(self.root, "import-plan", str(self.plan))
        self.assertEqual(out["missing"], [1])
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["depends_on"], [])

    def test_renumbered_started_task_refused(self):
        # Catches (review 2): after renumbering, a done item silently taking another task's title and work.
        run_cli(self.root, "import-plan", str(self.plan))
        run_cli(self.root, "move", "OMI-3", "--stage", "done")
        text = self.plan.read_text(encoding="utf-8")
        text = text[:text.index("### Task 2:")] + text[text.index("### Task 3:"):].replace("### Task 3: Gamma", "### Task 2: Gamma")
        self.plan.write_text(text, encoding="utf-8")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1)
        for part in ("Task 2 'Gamma'", "OMI-4", "OMI-3 (done, 'Beta')", "renumbered"):
            self.assertIn(part, err)
        self.assertEqual(run_cli_json(self.root, "show", "OMI-3")["title"], "Beta")      # nothing written

    def test_title_from_heading_without_plan(self):
        # Catches: a BOM or a "... Plan" heading falling back to the file name as the feature title.
        self.plan.write_text("\ufeff# Squad fixes Plan\n\n### Task 1: A\n", encoding="utf-8")
        run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["title"], "Squad fixes")

    def test_type_sets_feature_kind(self):
        self._header("**Type:** change")
        run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(run_cli_json(self.root, "show", "OMI-1")["kind"], "change")
        self._header("**Type:** story")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1); self.assertIn("story", err)

    def test_epic_and_milestone_lines(self):
        run_cli(self.root, "add", "epic", "Shop epic")                          # OMI-1
        run_cli(self.root, "milestone", "add", "M1"); run_cli(self.root, "milestone", "add", "M2")
        self._header("**Epic:** OMI-1\n**Milestone:** M1")
        self.assertEqual(run_cli_json(self.root, "import-plan", str(self.plan))["feature"], "OMI-2")
        shown = [run_cli_json(self.root, "show", f"OMI-{n}") for n in range(2, 6)]
        self.assertEqual(shown[0]["parent"], "OMI-1")
        self.assertEqual([s["milestone"] for s in shown], ["M1"] * 4)
        self.assertEqual([s["parent"] for s in shown[1:]], ["OMI-2"] * 3)
        self._header("**Epic:** OMI-1\n**Milestone:** M2")                     # re-import keeps them in sync
        self.assertIn("OMI-3", run_cli_json(self.root, "import-plan", str(self.plan))["updated"])
        self.assertEqual([run_cli_json(self.root, "show", f"OMI-{n}")["milestone"] for n in range(2, 6)], ["M2"] * 4)
        self._header("")                                                        # no lines: left as they are
        run_cli(self.root, "import-plan", str(self.plan))
        f = run_cli_json(self.root, "show", "OMI-2")
        self.assertEqual((f["parent"], f["milestone"]), ("OMI-1", "M2"))

    def test_epic_and_milestone_must_exist(self):
        run_cli(self.root, "add", "task", "Not an epic")                        # OMI-1
        self._header("**Milestone:** v9")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1); self.assertIn("milestone add", err)
        self._header("**Epic:** OMI-1")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1); self.assertIn("epic", err)
        self.assertEqual(len(run_cli_json(self.root, "list")), 1)               # nothing written

    def _header(self, lines):
        self.plan.write_text(FIXTURE.read_text(encoding="utf-8").replace("**Goal:**", f"{lines}\n\n**Goal:**"),
                             encoding="utf-8")

    def test_relative_plan_path_is_from_root(self):
        # Catches (review 5): `import-plan docs/plans/x.md` failing when the shell's cwd is not the workspace.
        out = run_cli_json(self.root, "import-plan", "docs/plans/shop.md")
        self.assertEqual(out["created"][0], "OMI-1")

    def test_unknown_dependency_and_missing_file_exit_1(self):
        self.plan.write_text(self.plan.read_text(encoding="utf-8").replace("Depends:** Task 1", "Depends:** Task 9"),
                             encoding="utf-8")
        code, _, err = run_cli(self.root, "import-plan", str(self.plan))
        self.assertEqual(code, 1); self.assertIn("Task 9", err)
        self.assertEqual(run_cli_json(self.root, "list"), [])        # all or nothing
        self.assertEqual(run_cli(self.root, "import-plan", str(self.root / "nope.md"))[0], 1)


class Unaffected(unittest.TestCase):
    TASK = "### Task 1: A\n\n**Files:**\n- Modify: `a/m.py`\n{extra}\n"

    def test_unaffected_is_not_a_file(self):
        task = parse_plan(self.TASK.format(extra="- Unaffected: `a/t.py` (fixtures only)"))["tasks"][0]
        self.assertEqual((task["files"], task["unaffected"]), ([("modify", "a/m.py")], ["a/t.py"]))

    def test_unaffected_needs_a_reason(self):
        with self.assertRaisesRegex(BoardError, r"plan: Task 1: Unaffected needs a reason in \(\.\.\.\)"):
            parse_plan(self.TASK.format(extra="- Unaffected: `a/t.py`"))

    def test_unaffected_in_fence_is_ignored(self):
        task = parse_plan(self.TASK.format(extra="```\n- Unaffected: `a/t.py`\n```"))["tasks"][0]
        self.assertEqual(task["unaffected"], [])

    def test_import_plan_text_has_the_finding_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = workspace(tmp, "r")
            (root / "r/tests").mkdir(parents=True)
            (root / "r/scripts/pkg").mkdir(parents=True)
            (root / "r/tests/test_x.py").write_text("from pkg import m\n", encoding="utf-8")
            plan = root / "docs/plans/p.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# P Plan\n\n" + self.TASK.format(extra="").replace("a/m.py", "r/scripts/pkg/m.py")
                            .replace("`r/", "`"), encoding="utf-8")
            code, out, _ = run_cli(root, "import-plan", "docs/plans/p.md")
        self.assertEqual(code, 0)
        self.assertIn("Task 1: tests/test_x.py uses scripts/pkg/m.py: add it to Files or mark it Unaffected", out)

    def test_import_plan_text_has_the_folder_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = workspace(tmp, "r")
            (root / "r/omi-squad/tests").mkdir(parents=True)
            plan = root / "docs/plans/p.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("# P Plan\n\n### Task 1: A\n\n**Files:**\n- Modify: `r/a.py`\n\n"
                            "- [ ] Step 4: Run\n\nRun: `python3 -m pytest -q omi-squad/tests`\n", encoding="utf-8")
            code, out, _ = run_cli(root, "import-plan", "docs/plans/p.md")
        self.assertEqual(code, 0)
        self.assertIn("warning: Task 1: Step 4 runs the whole folder omi-squad/tests:"
                      " run only the task's test files (the gate runs the suites)", out)


class RepoAndFilesGuards(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _plan(self, root, text=None):
        plan = root / "docs/plans/shop.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(text if text is not None else FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
        return plan

    def test_single_app_repo_is_used(self):
        root = workspace(self._tmp.name, "apps/web")
        run_cli_json(root, "import-plan", str(self._plan(root)))
        self.assertEqual({run_cli_json(root, "show", k)["repo"] for k in ("OMI-1", "OMI-2", "OMI-4")}, {"apps/web"})

    def test_two_app_repos_refuse_and_write_nothing(self):
        root = workspace(self._tmp.name, "a", "b")
        code, _, err = run_cli(root, "import-plan", str(self._plan(root)))
        self.assertEqual(code, 1)
        self.assertIn("import-plan: no repo for docs/plans/shop.md; pass --repo (one of: a, b)", err)
        self.assertEqual(run_cli_json(root, "list"), [])

    def test_no_app_repo_refuses(self):
        root = make_root(self._tmp.name)
        code, _, err = run_cli(root, "import-plan", str(self._plan(root)))
        self.assertEqual(code, 1)
        self.assertIn("no repo for docs/plans/shop.md; pass --repo (one of: )", err)

    def test_explicit_repo_wins(self):
        root = workspace(self._tmp.name, "a", "b")
        run_cli_json(root, "import-plan", str(self._plan(root)), "--repo", "b")
        self.assertEqual(run_cli_json(root, "show", "OMI-2")["repo"], "b")

    def test_reimport_fills_task_without_repo(self):
        root = workspace(self._tmp.name, "a", "b")
        plan = self._plan(root)
        run_cli_json(root, "import-plan", str(plan), "--repo", "r")
        conn = open_board(root)
        conn.execute("UPDATE items SET repo_path=NULL WHERE key='OMI-3'")
        conn.commit()
        conn.close()
        run_cli_json(root, "import-plan", str(plan))
        self.assertEqual([run_cli_json(root, "show", k)["repo"] for k in ("OMI-1", "OMI-2", "OMI-3")], ["r", "r", "r"])

    def test_unknown_files_bullet_refuses_and_writes_nothing(self):
        root = workspace(self._tmp.name, "a")
        text = FIXTURE.read_text(encoding="utf-8").replace("- Modify: `b.py`", "- Modify (note): `b.py`", 1)
        code, _, err = run_cli(root, "import-plan", str(self._plan(root, text)))
        self.assertEqual(code, 1)
        self.assertIn("docs/plans/shop.md: Task 1: Files line not understood: '- Modify (note): `b.py`'"
                      " (use - Create:, - Modify:, - Test: or - Unaffected:)", err)
        self.assertEqual(run_cli_json(root, "list"), [])

    def test_indented_continuation_is_allowed(self):
        text = "### Task 1: A\n\n**Files:**\n- Create: `a.py`\n  more words\n- Test: `t.py`\n"
        self.assertEqual(parse_plan(text)["tasks"][0]["files"], [("create", "a.py"), ("test", "t.py")])
        # Catches: a bold line right after a Files block (no blank line) refused as an unknown bullet.
        task = parse_plan(text + "**Depends:** none\n")["tasks"][0]
        self.assertEqual((task["files"], task["depends"]), ([("create", "a.py"), ("test", "t.py")], []))

    def test_every_fixture_plan_and_the_plan_template_parses(self):
        # The gate runs this suite, so it reads the fixtures and the task template of the omi-skills plan skill
        # (from its first `### Task` line to the end of its ```` fenced block), not a workspace's docs/plans.
        texts = {path.name: path.read_text(encoding="utf-8") for path in sorted(FIXTURES.glob("*plan*.md"))}
        lines = (Path(__file__).resolve().parents[2] / "omi-skills/skills/plan/SKILL.md").read_text(
            encoding="utf-8").splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("### Task "))
        end = next(i for i in range(start, len(lines)) if lines[i].strip() == "````")
        # `N` is the template's placeholder; 1 makes its heading a task heading the parser reads.
        texts["omi-skills plan template"] = "\n".join(lines[start:end]).replace("### Task N:", "### Task 1:", 1)
        self.assertEqual(len(texts), 3)
        for name, text in texts.items():
            with self.subTest(plan=name):
                try:
                    self.assertTrue(parse_plan(text, name)["tasks"])
                except BoardError as exc:
                    self.fail(str(exc))


if __name__ == "__main__":
    unittest.main()
