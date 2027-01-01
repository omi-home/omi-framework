"""plans.domain.plan_parser: parse a plan's header, tasks, Files, Depends, Risk, Level and Design."""
import re
import unittest
from pathlib import Path

from omi_board.plans.domain.plan_parser import parse_plan
from omi_board.shared.domain.errors import BoardError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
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

    def test_spaced_path_in_path_list(self):
        # Catches (OMI-556): a Files path containing a space dropped at import, and a `(...)` note read as a path.
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Modify: `docs/my file.md:3-9`, `b.py` (keep `run all`), `c d/e.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"],
                         [("modify", "docs/my file.md"), ("modify", "b.py"), ("modify", "c d/e.py")])

    def test_first_spaced_span_after_leading_prose_is_a_path(self):
        # Catches: the bullet's first span dropped because prose before it ("new") is not separators-only.
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Modify: new `my file.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"], [("modify", "my file.py")])

    def test_spaced_path_after_and(self):
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Modify: `a.py` and `my file.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"],
                         [("modify", "a.py"), ("modify", "my file.py")])

    def test_spaced_path_after_parenthesised_notes(self):
        # Catches: a `(...)` note (calling `run()`, nested, or holding a `f(` span) ends the path list, so the
        # spaced path after it is dropped; the notes themselves must not be read as paths either.
        for note in ("(calls `run()`) ", "(keep (x)) ", "(new `f(` call) "):
            with self.subTest(note=note):
                text = ("### Task 1: A\n\n**Files:**\n"
                        f"- Modify: `b.py` {note}, `c d/e.py`\n")
                self.assertEqual(parse_plan(text)["tasks"][0]["files"],
                                 [("modify", "b.py"), ("modify", "c d/e.py")])

    def test_spaced_path_after_a_skipped_prose_span_is_not_a_path(self):
        # Catches: a prose code span at depth 0 skipped as prose, yet the spaced span after it taken as a path.
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Modify: `a.py` L12-14, new `border: 1px solid`, `also spaced.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"], [("modify", "a.py")])

    def test_spaced_path_after_a_paren_note_without_gap(self):
        # Catches: a spaced path right after a `(...)` note (empty gap) dropped because the gap must be non-empty.
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Modify: `a.py`(new)`c d.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"],
                         [("modify", "a.py"), ("modify", "c d.py")])

    def test_spaced_path_after_an_empty_span_is_not_a_path(self):
        # Catches: an empty span at depth 0 skipped silently, leaving the gap separators-only, so the spaced
        # span after it is taken as a path (the skipped span must itself break the gap).
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Modify: `a.py`, ``, `my file.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"], [("modify", "a.py")])

    def test_spaced_phrase_after_prose_is_not_a_path(self):
        # Catches: a code phrase in the prose after a path stored as a file, while a later plain path still counts.
        text = ("### Task 1: A\n\n**Files:**\n"
                "- Modify: `a.py` L12-14, new `border: 1px solid`; `x.py`\n")
        self.assertEqual(parse_plan(text)["tasks"][0]["files"],
                         [("modify", "a.py"), ("modify", "x.py")])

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


class Unaffected(unittest.TestCase):
    TASK = "### Task 1: A\n\n**Files:**\n- Modify: `a/m.py`\n{extra}\n"

    def test_unaffected_is_not_a_file(self):
        task = parse_plan(self.TASK.format(extra="- Unaffected: `a/t.py` (fixtures only)"))["tasks"][0]
        self.assertEqual((task["files"], task["unaffected"]), ([("modify", "a/m.py")], ["a/t.py"]))

    def test_unaffected_path_may_contain_a_space(self):
        task = parse_plan(self.TASK.format(extra="- Unaffected: `t/my test.py` (fixtures only)"))["tasks"][0]
        self.assertEqual(task["unaffected"], ["t/my test.py"])

    def test_unaffected_needs_a_reason(self):
        with self.assertRaisesRegex(BoardError, r"plan: Task 1: Unaffected needs a reason in \(\.\.\.\)"):
            parse_plan(self.TASK.format(extra="- Unaffected: `a/t.py`"))

    def test_unaffected_in_fence_is_ignored(self):
        task = parse_plan(self.TASK.format(extra="```\n- Unaffected: `a/t.py`\n```"))["tasks"][0]
        self.assertEqual(task["unaffected"], [])


class RunOnly(unittest.TestCase):
    TASK = "### Task 1: A\n\n`t/test_a.py` is run.\n\n**Files:**\n{files}\n\n**Depends:** none\n\n{below}\n"
    USES = "- Modify: `a.py`\n- Test: `t/test_a.py` (uses a.py)"

    def _task(self, files=USES, below="- [ ] **Step 1:** change `a.py`."):
        return parse_plan(self.TASK.format(files=files, below=below))["tasks"][0]

    def test_a_uses_test_is_run_only(self):
        task = self._task()
        self.assertEqual(task["run_only"], ["t/test_a.py"])
        self.assertEqual(task["files"], [("modify", "a.py"), ("test", "t/test_a.py")])

    def test_a_uses_test_named_in_a_step_is_edited(self):
        for below in ("- [ ] **Step 1:** extend `t/test_a.py`.", "- [ ] **Step 1:** extend test_a.py.",
                      "- [ ] **Step 1:** run `test_a.py::Case::test_x`.",
                      "**Interfaces:**\n\n```\npytest t/test_a.py\n```", "| `test_a.py` | one row |"):
            with self.subTest(below=below):
                self.assertEqual(self._task(below=below)["run_only"], [])

    def test_a_longer_file_name_does_not_name_the_test(self):
        # Catches: a search for the bare text, which finds test_a.py in the name of another file.
        self.assertEqual(self._task(below="Extend `t/my_test_a.py` and `t/test_a.pyi`.")["run_only"], ["t/test_a.py"])

    def test_a_plain_test_is_edited(self):
        self.assertEqual(self._task(files="- Test: `t/test_a.py`")["run_only"], [])
        self.assertEqual(self._task(files="- Test: `t/test_a.py` (new cases)")["run_only"], [])

    def test_a_uses_test_in_another_bullet_is_edited(self):
        # Catches: only the first bullet of a path deciding, so a Modify below its Test is not seen.
        uses = "- Test: `t/test_a.py` (uses a.py)"
        for other in ("- Modify: `t/test_a.py`", "- Create: `t/test_a.py`", "- Test: `t/test_a.py`"):
            for files in (f"{uses}\n{other}", f"{other}\n{uses}"):
                with self.subTest(files=files):
                    self.assertEqual(self._task(files=files)["run_only"], [])


class Fixes(unittest.TestCase):
    TASK = "### Task 1: A\n\n{extra}\n"

    def test_fixes_line_alone(self):
        task = parse_plan(self.TASK.format(extra="**Fixes:** FB-81, FB-90"))["tasks"][0]
        self.assertEqual(task["fixes"], ["FB-81", "FB-90"])

    def test_fixes_beside_depends_with_middle_dot(self):
        text = self.TASK.format(extra="**Depends:** none · **Fixes:** FB-7 · **Risk:** low")
        task = parse_plan(text)["tasks"][0]
        self.assertEqual((task["depends"], task["fixes"], task["risk"]), ([], ["FB-7"], "low"))

    def test_fixes_in_fence_is_ignored(self):
        task = parse_plan(self.TASK.format(extra="```\n**Fixes:** FB-7\n```"))["tasks"][0]
        self.assertEqual(task["fixes"], [])

    def test_each_key_once_in_order(self):
        task = parse_plan(self.TASK.format(extra="**Fixes:** FB-7, FB-3, FB-7"))["tasks"][0]
        self.assertEqual(task["fixes"], ["FB-7", "FB-3"])

    def test_no_fixes_line_gives_an_empty_list(self):
        task = parse_plan(self.TASK.format(extra="**Depends:** none"))["tasks"][0]
        self.assertEqual(task["fixes"], [])

    def test_fixes_after_a_middle_dot(self):
        text = self.TASK.format(extra="**Depends:** none · **Risk:** low · **Fixes:** FB-1, FB-2")
        task = parse_plan(text)["tasks"][0]
        self.assertEqual(task["fixes"], ["FB-1", "FB-2"])

    def test_fixes_before_a_middle_dot(self):
        text = self.TASK.format(extra="**Fixes:** FB-1 · **Risk:** low")
        task = parse_plan(text)["tasks"][0]
        self.assertEqual(task["fixes"], ["FB-1"])

    def test_indented_fixes_line(self):
        task = parse_plan(self.TASK.format(extra="  **Fixes:** FB-1"))["tasks"][0]
        self.assertEqual(task["fixes"], ["FB-1"])

    def test_fixes_in_prose_bullet_is_ignored(self):
        prose = "- the first `**Fixes:**` in the task outside a fence"
        task = parse_plan(self.TASK.format(extra=prose))["tasks"][0]
        self.assertEqual(task["fixes"], [])

    def test_fixes_in_heading_backticks_is_ignored(self):
        text = "### Task 4: a plan's `**Fixes:**` line\n\n**Depends:** none\n"
        task = parse_plan(text)["tasks"][0]
        self.assertEqual(task["fixes"], [])

    def test_fixes_line_after_prose_bullet_is_read(self):
        prose = "- the first `**Fixes:**` in the task outside a fence\n**Fixes:** FB-3"
        task = parse_plan(self.TASK.format(extra=prose))["tasks"][0]
        self.assertEqual(task["fixes"], ["FB-3"])


class RepoAndFilesGuards(unittest.TestCase):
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
        lines = (Path(__file__).resolve().parents[4] / "omi-skills/skills/plan/SKILL.md").read_text(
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


class SubTasks(unittest.TestCase):
    GROUP = ("### Task 5: Group\n\n**Files:**\n- Modify: `common.py`\n"
             "- Test: `t/common_test.py` (uses common.py)\n"
             "- Unaffected: `docs/common.md` (documentation only)\n"
             "**Depends:** Task 4 · **Risk:** medium · **Level:** medium\n\n"
             "The common introduction.\n\n"
             "### Task 5.1: First part\n\n**Files:**\n- Modify: `a.py`\n"
             "**Depends:** Task 1 · **Risk:** low · **Level:** low\n\n"
             "### Task 5.2: Second part\n\n**Files:**\n- Modify: `b.py`\n"
             "**Depends:** Task 3, Task 4 · **Risk:** low · **Level:** low\n\n"
             "### Task 6: After\n\n**Files:**\n- Modify: `c.py`\n"
             "**Depends:** Task 5 · **Risk:** low · **Level:** low\n")

    def test_sub_tasks_are_tasks_of_their_own(self):
        plan = parse_plan(self.GROUP)
        self.assertEqual([t["number"] for t in plan["tasks"]], [5, "5.1", "5.2", 6])
        self.assertEqual([type(t["number"]) for t in plan["tasks"]], [int, str, str, int])
        self.assertEqual([t["group"] for t in plan["tasks"]], [True, False, False, False])
        group, first, second, after = plan["tasks"]
        self.assertIn("The common introduction.", group["body"])
        self.assertEqual((group["files"], group["run_only"], group["unaffected"]), ([], [], []))
        self.assertEqual(first["files"], [("modify", "a.py")])
        self.assertEqual(second["files"], [("modify", "b.py")])
        self.assertEqual(first["depends"], [1])
        self.assertEqual(second["depends"], [3, 4])
        self.assertEqual(after["depends"], [5])

    def test_a_sub_task_gets_the_design_of_its_group(self):
        text = ("### Task 5: Group\n**Design:** `docs/design/group.html`\n\n"
                "### Task 5.1: First\n**Design:** `docs/design/first.html`\n\n"
                "### Task 5.2: Second\nNo design here.\n")
        tasks = parse_plan(text)["tasks"]
        self.assertEqual([t["design"] for t in tasks],
                         ["docs/design/group.html", "docs/design/first.html", "docs/design/group.html"])

    def test_depends_on_sub_tasks(self):
        cases = [
            ("Task 5.1", ["5.1"]),
            ("Task 5.1, Task 5.3", ["5.1", "5.3"]),
            ("Task 5.1-5.3", ["5.1", "5.2", "5.3"]),
            ("Task 1-3", [1, 2, 3]),
            ("Task 3-1", []),
        ]
        for depends, expected in cases:
            with self.subTest(depends=depends):
                text = f"### Task 6: After\n\n**Depends:** {depends}\n"
                self.assertEqual(parse_plan(text)["tasks"][0]["depends"], expected)
        for refused in ("Task 4-5.2", "Task 5.1-6.2", "Task 5.3-5.1"):
            with self.subTest(refused=refused):
                with self.assertRaisesRegex(BoardError,
                                           rf"^Depends: '{re.escape(refused)}' is no range: name each task$"):
                    parse_plan(f"### Task 6: After\n\n**Depends:** {refused}\n")

    def test_a_sub_task_without_its_group(self):
        with self.assertRaisesRegex(BoardError, r"^Task 5\.1: the plan has no Task 5$"):
            parse_plan("### Task 5.1: Orphan\n")

    def test_a_second_level_is_refused(self):
        with self.assertRaisesRegex(BoardError, r"^Task 5\.1\.2: only one level of sub-tasks is allowed$"):
            parse_plan("### Task 5.1: A\n\n### Task 5.1.2: Deep\n")

    def test_malformed_number_raises_with_parse_message(self):
        with self.assertRaisesRegex(BoardError, r"^Task 5\.0: number sub-tasks 5\.1, 5\.2, and so on$"):
            parse_plan("### Task 5.0: Bad\n")


if __name__ == "__main__":
    unittest.main()
