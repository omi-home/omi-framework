"""Lint for omi-skills: one skill per job, valid frontmatter, no dangling paths.

Run from omi-framework/: python -m unittest discover -s omi-skills/tests -v
"""
import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN / "skills"
EXPECTED_SKILLS = [
    "brainstorm", "plan", "execute", "debug", "lean", "review",
    "review-feedback", "audit", "ui-design", "e2e", "commit", "brief", "setup", "database",
    "backend", "quality-control", "framework-feedback",
]
SOURCE_NAMES = re.compile(
    r"(?i)superpowers|ponytail|caveman|\bcave\b|lean-build|ui-ux-pro-max"
)
PATH_PREFIX = r"(?:references|scripts|ui)/"
BACKTICK_PATH = re.compile(r"`(" + PATH_PREFIX + r"[^`\s]+)`")
LINK_PATH = re.compile(r"\]\((" + PATH_PREFIX + r"[^)\s]+)\)")


def parse_frontmatter(text):
    """Return a dict from the block between the first two '---' lines.

    Supports `key: value` and folded/literal blocks (`key: >` / `key: |`).
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    try:
        end = lines.index("---", 1)
    except ValueError:
        return {}
    meta, key, block = {}, None, None
    for line in lines[1:end]:
        if block is not None and (line.startswith((" ", "\t")) or not line.strip()):
            block.append(line.strip())
            continue
        if block is not None:
            meta[key] = " ".join(p for p in block if p)
            block = None
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if value in (">", "|", ">-", "|-"):
            block = []
        else:
            meta[key] = value.strip("\"'")
    if block is not None:
        meta[key] = " ".join(p for p in block if p)
    return meta


def skill_dirs():
    return sorted(p for p in SKILLS.iterdir() if p.is_dir()) if SKILLS.is_dir() else []


def skill_meta(d):
    return parse_frontmatter((d / "SKILL.md").read_text(encoding="utf-8"))


class SkillLint(unittest.TestCase):
    def test_expected_skills_present(self):
        self.assertTrue(SKILLS.is_dir(), f"missing {SKILLS}")
        self.assertEqual({d.name for d in skill_dirs()}, set(EXPECTED_SKILLS))

    def test_frontmatter(self):
        for d in skill_dirs():
            with self.subTest(skill=d.name):
                self.assertTrue((d / "SKILL.md").is_file(), "SKILL.md missing")
                meta = skill_meta(d)
                self.assertEqual(meta.get("name"), d.name)
                desc = meta.get("description", "")
                self.assertTrue(desc, "description missing")
                self.assertLessEqual(len(desc), 1024)
                self.assertIn("Từ khoá:", desc)

    def test_descriptions_name_alternatives(self):
        for d in skill_dirs():
            if d.name == "brief":
                continue
            with self.subTest(skill=d.name):
                self.assertRegex(skill_meta(d).get("description", ""), r"[Nn]ot for")

    def test_referenced_paths_exist(self):
        for d in skill_dirs():
            for md in d.rglob("*.md"):
                text = md.read_text(encoding="utf-8")
                for ref in BACKTICK_PATH.findall(text) + LINK_PATH.findall(text):
                    ref = ref.split("#")[0].rstrip(".,;:")
                    if "<" in ref:
                        continue
                    with self.subTest(skill=d.name, file=md.name, ref=ref):
                        if "*" in ref:
                            self.assertTrue(list(d.glob(ref)), f"no match for {ref}")
                        else:
                            self.assertTrue((d / ref).exists(), f"{ref} not found")

    def test_no_source_names(self):
        if not SKILLS.is_dir():
            self.fail(f"missing {SKILLS}")
        for f in SKILLS.rglob("*"):
            if not f.is_file():
                continue
            text = f.read_text(encoding="utf-8", errors="ignore")
            for n, line in enumerate(text.splitlines(), 1):
                m = SOURCE_NAMES.search(line)
                if m:
                    self.fail(f"{f.relative_to(SKILLS)}:{n} mentions '{m.group(0)}'")

    def test_quality_control_skill(self):
        skill = (SKILLS / "quality-control/SKILL.md").read_text(encoding="utf-8")
        for term in ("PASS", "FAIL", "CANNOT_CHECK", "acceptance.md"):
            self.assertIn(term, skill)
        brainstorm = (SKILLS / "brainstorm/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## Acceptance criteria", brainstorm)

    def test_quality_control_allows_the_role_s_marked_stand_in(self):
        # Catches: the skill forcing CANNOT_CHECK where the role's rules allow a marked stand-in for a missing tool.
        skill = (SKILLS / "quality-control/SKILL.md").read_text(encoding="utf-8")
        bullet = skill.partition("- **CANNOT_CHECK:**")[2].partition("\n\n")[0]
        self.assertIn("marked stand-in", " ".join(bullet.split()))

    def test_framework_feedback_skill(self):
        # Catches: the command missing its parts, --redact sent with an empty list, or --project taking the framework's name.
        text = (SKILLS / "framework-feedback/SKILL.md").read_text(encoding="utf-8")
        for needle in ("field-feedback add", "--redact", "installed_plugins.json", "project's own bugs",
                       "only when the list is not empty", "this project's folder name", "`project_label` is `false`, add this project's folder name"):
            self.assertIn(needle, text)

    def test_body_length(self):
        for d in skill_dirs():
            with self.subTest(skill=d.name):
                lines = (d / "SKILL.md").read_text(encoding="utf-8").splitlines()
                self.assertLessEqual(len(lines), 500)

    def test_plan_handoff_runs_the_plan_check_before_approval(self):
        # Catches: a plan writer asking for approval while the plan check's warnings go unseen.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        handoff = text.split("## Handoff", 1)[1].strip()
        self.assertIn("omi-lint.py plan <plan> --repo <repo>", handoff)
        self.assertIn("before asking for approval", handoff)
        self.assertIn("fix every line and warning it prints", handoff)

    def test_plan_handoff_names_draft_review(self):
        # Catches: a plan asking for approval without the independent review.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("review-draft", text.split("## Handoff", 1)[1])

    def test_plan_reads_project_constraints_before_approval(self):
        # Catches: a plan repeating or contradicting the constraints in omi-setting.json instead of raising it.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn(".omi/omi-setting.json", text)
        self.assertIn("do not repeat its lines", text)
        self.assertIn("before asking for approval", text)
        self.assertIn("contradiction", text)
        self.assertEqual(text.count("omi-setting.json"), 1)

    def test_plan_states_constraints_guidance_once(self):
        # Catches: the same guidance duplicated in the body, drifting apart on the next edit.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("constraints"), 2)

    def test_config_documents_project_constraints_in_task_packets(self):
        # Catches: the constraints setting being undocumented, so packet authors omit or silently ignore it.
        text = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        self.assertIn("`constraints`", text)
        self.assertIn("task packet", text)
        self.assertIn("missing or blank", text)

    def test_config_go_coverage_example_uses_coverpkg(self):
        # Catches: a Go coverage example that counts code run by another package's tests as untested.
        text = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        self.assertIn("go test -coverpkg=./... -coverprofile=coverage.out ./...", text)
        self.assertIn("Without `-coverpkg`", text)

    def test_plan_template_has_squad_lines(self):
        # Catches: plans that omi_board.py import-plan cannot read dependencies, risk or designs from.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        for term in ("**Depends:**", "**Risk:** low | medium | high · **Level:** low | medium | high", "**Design:**"):
            self.assertIn(term, text)

    def test_plan_names_feedback_it_fixes(self):
        # Catches: a plan task fixing a board feedback report without naming it, so the report never closes.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("**Fixes:** FB-81, FB-90", text)
        self.assertIn("the report closes when the task is done", text)

    def test_plan_runs_only_the_task_tests(self):
        # Catches: a plan whose Run step names a whole test folder, so the engineer reruns a suite the gate runs.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Run steps name only the task's own test files", text)

    def test_plan_pytest_files_use_parallel_xdist(self):
        # Catches: a plan step running whole pytest files serially instead of in parallel.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("-n 10 --dist worksteal", text)

    def test_plan_names_may_drop_marker(self):
        # Catches: a plan that drops tests on purpose without the gate marker, so the gate refuses it.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("**Tests:** may drop (<reason>)", text)
        self.assertIn("gate refuses a net loss of test definitions", text)
        self.assertIn("on its own line of the task", text)
        self.assertIn("or assertion lines", text)

    def test_plan_names_comments_may_drop_marker(self):
        # Catches: a plan deleting comments on purpose without the marker, so the gate refuses it.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("**Comments:** may drop (<reason>)", text)
        self.assertIn("net loss of comment, docstring or `shortcut:` lines", text)

    def test_plan_updates_spec_on_departure(self):
        # Catches: a plan that reinterprets its spec in a note, so quality-control checks stale criteria.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("edit the spec to match", text)
        self.assertIn("quality-control checks the spec's words", text)

    def test_plan_without_spec_gets_acceptance_criteria(self):
        # Catches: a spec-less plan that quality-control can only judge by its goal and process rules.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## Acceptance criteria", text)
        self.assertIn("process rules never go there", text)

    def test_plan_of_a_part_of_its_spec_names_the_criteria_it_covers(self):
        # Catches: quality control checking a plan that covers part of a spec against the whole spec's list.
        text = " ".join((SKILLS / "plan/SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("A plan that covers a part of its spec also gets its own `## Acceptance criteria`", text)
        self.assertIn("quality-control reads the plan's list before the spec's", text)
        self.assertIn("When the plan covers a part of its spec: the criteria of the spec's list it covers", text)

    def test_criteria_are_checkable_in_the_workspace(self):
        # Catches: a criterion quality-control cannot check, because it points outside this workspace.
        for name in ("brainstorm", "plan"):
            with self.subTest(skill=name):
                text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("checkable with this workspace alone", " ".join(text.split()))

    def test_plan_level_below_risk_needs_a_reason(self):
        # Catches: a plan handing a risky task to a low engineer with no written reason.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("a lower Level needs a reason", text)
        self.assertIn("**Level:** low (cherry-pick only)", text)

    def test_plan_skill_limits_the_size_of_a_task(self):
        # Catches: a plan with oversized or over-split tasks, so the engineer pays for extra gates and reviews.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        for needle in ("1-4 source files", "12 rules", "one testable result"):
            self.assertIn(needle, text)

    def test_skills_state_the_current_check_rules(self):
        plan = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("a real file and a real test", plan)
        self.assertIn("`architecture rules off` warning instead of fixing it", plan)
        layout = (SKILLS / "ui-design/references/react-nextjs-layout.md").read_text(encoding="utf-8")
        for line in layout.splitlines():
            self.assertFalse(line.lstrip().startswith("middleware.ts"), line)
        self.assertIn("(middleware.ts before Next.js 16)", layout)
        go = (SKILLS / "backend/references/go.md").read_text(encoding="utf-8")
        self.assertIn("_internal_test.go", go)
        self.assertIn("//go:build", go)

    def test_core_names_solid_clean_architecture(self):
        # Catches: the always-on conventions losing the one-responsibility rules every session starts with.
        core = (PLUGIN / "core" / "core.md").read_text(encoding="utf-8")
        self.assertIn("SOLID and Clean Architecture", core)
        self.assertIn("domain never does I/O", core)

    def test_backend_names_clean_layers(self):
        # Catches: the backend skill teaching flat handler/service/repository files again.
        text = (SKILLS / "backend/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("use_cases/", text)
        self.assertIn("ports.py", text)

    def test_review_names_architecture_check(self):
        # Catches: an architecture violation downgraded to a nit, which never blocks a task.
        text = (SKILLS / "review/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Architecture", text)
        self.assertIn("never nit", text)

    def test_review_feedback_asks_about_a_repeated_mechanism(self):
        # Catches: the review-feedback skill not asking to reconsider a mechanism a second round of risks names.
        text = (SKILLS / "review-feedback/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("**Two rounds in a row with risks in the same mechanism:** before another fix, ask whether "
                      "the mechanism can be removed or made simpler. A third patch on it is the most expensive "
                      "answer.", text)

    def test_plan_self_review_checks_criteria_for_every_variant(self):
        # Catches: a plan whose acceptance criterion has a task for only one harness, stack, system or role.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Each acceptance criterion has a task for every variant it covers "
                      "(harness, stack, system, role), or is narrowed.", text)

    def test_plan_and_review_hold_the_no_test_rules(self):
        # Catches: a plan the gate refuses for a missing test, because the skills never said the note exists.
        plan = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("(no test: <reason>)", plan)
        self.assertIn("grep its callers", plan)
        review = (SKILLS / "review/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("A module the task's Files mark (no test: <reason>) is exempt.", review)

    def test_engineer_and_reviewer_share_the_five_test_rules(self):
        # Catches: a rule the reviewer checks that the engineer never read, or the two texts drifting apart.
        rules = ("- A test fails when the check it covers is deleted.",
                 "- Each refusal and error branch has a test.",
                 "- Fixtures can expose the bug: a user without rights, names outside ASCII, contents compared and not "
                 "only length.",
                 "- Concurrency tests wait on an event and end in a failure, not a hang.",
                 "- Set-up is reused, not copied.")
        for name in ("execute/references/testing.md", "review/SKILL.md"):
            lines = [line.strip() for line in (SKILLS / name).read_text(encoding="utf-8").splitlines()]
            for rule in rules:
                with self.subTest(file=name, rule=rule):
                    self.assertIn(rule, lines)

    def test_review_quick_format_has_no_emoji(self):
        # Catches: severity emoji or a missing file/Verdict in the quick format.
        review = (SKILLS / "review/SKILL.md").read_text(encoding="utf-8")
        board = (PLUGIN.parent / "omi-board/skills/board/SKILL.md").read_text(encoding="utf-8")
        reviewer = (PLUGIN.parent / "omi-squad/templates/reviewer/AGENTS.md").read_text(encoding="utf-8")
        for text in (review, board, reviewer):
            self.assertIsNone(re.search("[\U0001F534\U0001F7E1\U0001F535\u2753]", text))
        self.assertIn("<file>:L<a>[-<b>]: <bug|risk|nit|q>:", review)
        for text in (review, reviewer):
            self.assertIn("The last line is `Verdict: ...`", text)
            self.assertIn("L27,L33", text)

    def test_plan_names_mirrored_test(self):
        # Catches: a plan creating a module without its mirrored test.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("mirrored test", text)

    def test_the_skill_says_how_to_split(self):
        # Catches: a plan writer splitting an oversized task sideways, losing dependencies or renumbering.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        bullet = next(line for line in text.splitlines() if "### Task 5.1:" in line)
        for term in ("### Task 5.2:", "one level only", "common introduction",
                     "its Files move to the sub-tasks", "waits for all of them", "never renumber"):
            self.assertIn(term, bullet)

    def test_lean_execute_audit_carry_single_responsibility(self):
        # Catches: a skill telling the engineer to grow a file with another job instead of splitting it.
        lean = (SKILLS / "lean/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("new file in its layer", lean)
        execute = (SKILLS / "execute/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("second responsibility", execute)
        audit = (SKILLS / "audit/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("several responsibilities", audit)
        self.assertIn("plan tasks", audit)

    def test_database_references_cover_conventions(self):
        # Catches: the database skill drifting from spec 6.6 / 6.9 (PostgreSQL projects in 0.4.0).
        pg = (SKILLS / "database/references/postgres.md").read_text(encoding="utf-8")
        dp = (SKILLS / "database/references/deploy.md").read_text(encoding="utf-8")
        for term in ("COMMENT ON", "created_at", "updated_at", "snake_case", "public/tables/"):
            self.assertIn(term, pg)
        for term in ("pgschema plan", "--plan plan.json", "db plan-check", "expand/contract"):
            self.assertIn(term, dp)

    def test_backend_references_match_templates(self):
        # Catches: a reference showing a layout the templates (and so omi-check) do not use.
        for stack, marker in (("go", "adapter/httpapi/"), ("python", "src/<pkg>/features/"),
                              ("dotnet", "src/<App>/Features/")):
            with self.subTest(stack=stack):
                text = (SKILLS / f"backend/references/{stack}.md").read_text(encoding="utf-8")
                self.assertIn(marker, text)

    def test_react_layout_reference(self):
        # Catches: the React/Next.js layout reference drifting from the templates and omi-check.
        text = (SKILLS / "ui-design/references/react-nextjs-layout.md").read_text(encoding="utf-8")
        for term in ("src/features/", "app/", "components/ui/", "shared/model/utils.ts",
                     "use-cases/", "eslint"):
            self.assertIn(term, text)

    def test_guides_name_the_lint_command_and_adapter_naming(self):
        # Catches: a guide that drops the lint command or the technology-named Go adapter folder.
        self.assertIn("golangci-lint run ./...", (SKILLS / "backend/references/go.md").read_text(encoding="utf-8"))
        self.assertIn("adapter/postgres/db/", (SKILLS / "backend/references/go.md").read_text(encoding="utf-8"))
        self.assertIn("named by its", (SKILLS / "backend/SKILL.md").read_text(encoding="utf-8"))

    def test_review_architecture_check_names_each_stacks_layout(self):
        # Catches: the reviewer applying one stack's flat layout to another, or missing a declared layer table.
        text = (SKILLS / "review/SKILL.md").read_text(encoding="utf-8")
        section = " ".join(text.partition("6. **Architecture**")[2].partition("7. **Lean:**")[0].split())
        for term in ("In a React or Next.js app `use-cases` call `api`, and `components` never do.",
                     "Python `domain/`, `use_cases/`, `adapters/`, `ports.py`",
                     "Go `domain/`, `usecase/`, `adapter/<technology>/`",
                     "TypeScript `src/features/<feature>/{domain,use-cases,adapters}` and `ports.ts`",
                     "React and Next.js `features/<feature>/{model,use-cases,api,components}`",
                     "layer table in the task packet's Global Constraints",
                     "A flat path that the task's Files fixed is one `risk` that ends with",
                     "`outside Files: <path>`: it goes to the board and does not stop the task."):
            with self.subTest(term=term):
                self.assertIn(term, section)

    def test_declared_layers_followed_by_backend_go_review_and_setup(self):
        # Catches: an engineer, reviewer or setup telling a by-layer app to use feature folders the table replaces.
        backend = (SKILLS / "backend/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`layers`", backend)
        self.assertIn("ports stay beside the layer that uses them", backend)
        go = (SKILLS / "backend/references/go.md").read_text(encoding="utf-8")
        self.assertIn("`layers`", go)
        self.assertIn("ports stay beside the layer that uses them", go)
        review = (SKILLS / "review/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`layers`", review)
        self.assertIn("in place of rules 2 and 3", review)
        self.assertIn("rules 1, 4, 5 and 6", review)
        self.assertIn("An app with `layers` in `.omi/omi-setting.json` (`skills.apps[]`)", review)
        setup = (SKILLS / "setup/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`layers`", setup)
        self.assertIn("offer to write its `layers` table", setup)
        self.assertIn("do not move its files", setup)

    def test_no_skill_names_omi_check_py(self):
        # Catches: a skill still telling the model to run the wrapper script instead of omi-lint's command.
        for f in SKILLS.rglob("*"):
            if not f.is_file():
                continue
            text = f.read_text(encoding="utf-8", errors="ignore")
            for n, line in enumerate(text.splitlines(), 1):
                if "omi-check.py" in line:
                    self.fail(f"{f.relative_to(SKILLS)}:{n} names omi-check.py: {line.strip()}")

    def test_config_related_example_uses_the_whole_suite_in_run(self):
        # Catches: the outer `run` of the related example holding {tests} instead of the full suite.
        text = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        self.assertIn('{"run": "python3 -m pytest -q omi-squad/tests",', text)
        self.assertIn('"related": {"run": "python3 -m pytest -q {tests}", "match": "omi-squad/tests/**/test_*.py"}',
                      text)
        self.assertIn("`?`, and every other character, `[` too, is literal", text)

    def test_config_documents_layers_below_the_app_but_cmd(self):
        # Catches: config.md still restricting declared Go layers to internal/ and omitting contracts/.
        text = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| `apps[].layers` |"))
        self.assertIn("any folder below the app but `cmd`", row)
        self.assertIn("`contracts` for the event types other services import", row)
        self.assertIn('"contracts": []', row)

    def test_config_documents_go_package_above_migrations(self):
        # Catches: config.md still refusing a Go package in the folder above its migrations.
        text = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| `apps[].migrations` |"))
        self.assertIn("a Go app with a `database`", row)
        self.assertIn("a Go package may sit in the first folder of the path", row)
        self.assertIn("`database/embed.go` for `database/scripts/migrations`", row)

    def test_config_doc_lists_all_stacks(self):
        # Catches: the setup reference drifting from the stacks omi-check supports.
        import helpers  # noqa: F401  (puts scripts/ on sys.path)
        from omi_skills.shared.domain.stacks import STACKS
        doc = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        for name in STACKS:
            with self.subTest(stack=name):
                self.assertIn(f"`{name}`", doc)

    def test_config_documents_the_typescript_stack(self):
        # Catches: setup reference omitting the stack's row, layout, feature folders or Node test command.
        text = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        row = next(line for line in text.splitlines() if line.startswith("| `apps[].stack` |"))
        self.assertIn("`typescript`", row)
        layout = text.partition("## Layout (`layout`) and naming (`naming`)")[2].partition(
            "## Architecture rules (`architecture`)")[0]
        lines = layout.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("- **`typescript`**"))
        ts = " ".join(lines[start:start + 2])
        for term in ("`src/features/<feature>/", "`src/shared/", "`src/entry/", "`*.config.*`", ".d.ts"):
            self.assertIn(term, ts)
        arch = " ".join(text.partition("## Architecture rules (`architecture`)")[2].partition(
            "Linter configs")[0].split())
        self.assertIn("`typescript` `src/features/<feature>`", arch)
        node = next(line for line in text.splitlines() if line.startswith("| Node ("))
        self.assertIn("`typescript`", node)

    def test_config_documents_public_files_for_web_apps(self):
        # Catches: the react and nextjs allowed paths omitting public/, which layout and naming leave alone.
        text = (SKILLS / "setup" / "references" / "config.md").read_text(encoding="utf-8")
        layout = text.partition("## Layout (`layout`) and naming (`naming`)")[2].partition(
            "## Architecture rules (`architecture`)")[0]
        blocks = layout.split("\n- **")
        for stack in ("react", "nextjs"):
            with self.subTest(stack=stack):
                block = next(b for b in blocks if b.startswith(f"`{stack}`**"))
                self.assertIn("`public/…` (any name)", block)

    def test_config_documents_linter_config_stacks(self):
        # Catches: the setup reference omitting a stack from the linter configs sentence.
        text = (SKILLS / "setup/references/config.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if line.startswith("Linter configs"))
        for stack in ("go", "react", "nextjs", "typescript"):
            with self.subTest(stack=stack):
                self.assertIn(f"`{stack}`", line)


    def test_backend_names_the_typescript_reference(self):
        # Catches: the backend skill teaching only Go, Python and .NET, so a TypeScript API is built flat.
        text = (SKILLS / "backend/SKILL.md").read_text(encoding="utf-8")
        desc = skill_meta(SKILLS / "backend").get("description", "")
        self.assertIn("TypeScript", desc)
        self.assertIn("TypeScript", text.partition("## 1. Read what applies")[0])
        step1 = text.partition("## 1. Read what applies")[2].partition("## 2. Feature anatomy")[0]
        self.assertIn("`typescript`", step1)
        self.assertIn("[typescript](references/typescript.md)", step1)
        ref = (SKILLS / "backend/references/typescript.md").read_text(encoding="utf-8")
        for term in ("src/features/", "ports.ts", "src/entry/", "Hono", "npm test",
                     "npx --no-install eslint .", "npx --no-install tsc --noEmit",
                     "src/entry/http/errors.ts"):
            with self.subTest(term=term):
                self.assertIn(term, ref)
        self.assertNotIn("shared/adapters/errors", ref)

    def test_setup_offers_the_style_tokens_rule(self):
        # Catches: setup never offering --tokens, so raw style values reach the gate unchecked.
        setup = (SKILLS / "setup/SKILL.md").read_text(encoding="utf-8")
        config = (SKILLS / "setup/references/config.md").read_text(encoding="utf-8")
        command = "<omi-setup> lint --app <path> --tokens <file>"
        for name, text in (("setup/SKILL.md", setup), ("config.md", config)):
            with self.subTest(file=name):
                self.assertIn("tokens file", text)
                self.assertIn(command, text)
                self.assertIn("`--tokens`", text)
                self.assertIn("`tokens-ok: <reason>`", text)
        step2 = setup.partition("## 2. Detect apps")[2].partition("## 3. Write the config")[0]
        self.assertIn("`typescript`", step2)
        self.assertIn("`tsconfig.json`", step2)
        step4 = setup.partition("## 4. Skeleton")[2].partition("## 5. Baseline")[0]
        self.assertIn("`typescript`", step4)
        self.assertIn("`react` or `nextjs`", step4)
        self.assertIn("stops the gate", step4)

    def test_ui_design_names_the_tokens_file(self):
        # Catches: components carrying raw colours, sizes and shadows instead of naming tokens.
        text = (SKILLS / "ui-design/SKILL.md").read_text(encoding="utf-8")
        section = text.partition("## Implementation")[2].partition("## Before delivering app UI")[0].lower()
        for term in ("tokens file", "raw colours", "sizes", "shadows", "a new value"):
            with self.subTest(term=term):
                self.assertIn(term, section)

    def test_plan_makes_the_tokens_file_the_first_task(self):
        # Catches: a plan adding a UI without turning the style check on, or adding a token in a component.
        text = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8")
        section = text.partition("## Tasks and steps")[2].partition("## Template")[0]
        for term in ("tokens file", "first task", "`--tokens <file>`", "new token", "lists that file",
                     "main session", "tokens: ok"):
            with self.subTest(term=term):
                self.assertIn(term, section)

    def test_plan_orders_the_tokens_check_between_engineer_and_main_session(self):
        # Catches: a plan letting the engineer write the settings file, or merging before the check runs.
        section = (SKILLS / "plan/SKILL.md").read_text(encoding="utf-8").partition("## Tasks and steps")[2]
        sentence = next(line for line in section.splitlines() if "--tokens <file>" in line)
        for term in ("python3 /opt/omi/engineer/scripts/omi_setup.py lint --root /ws --app <path> --tokens <file>",
                     "typescript@6", "scripts/check-tokens.mjs",
                     "node scripts/check-tokens.mjs <source folder> <tokens file>",
                     "main session", "settings file of an engineer is a copy"):
            with self.subTest(term=term):
                self.assertIn(term, sentence)

    def test_setup_says_main_session_runs_the_tokens_command(self):
        # Catches: an engineer running the style command and writing a copy of the settings file.
        step4 = (SKILLS / "setup/SKILL.md").read_text(encoding="utf-8").partition("## 4. Skeleton")[2]
        paragraph = step4.partition("- For a `react` or `nextjs` app")[2].partition("## 5. Baseline")[0]
        self.assertIn("omi-squad", paragraph)
        self.assertIn("main session", paragraph)

    def test_backend_and_readme_name_typescript_tests_and_backend(self):
        # Catches: backend section 5 omitting TypeScript beside-source tests, or README omitting the stack.
        backend = (SKILLS / "backend/SKILL.md").read_text(encoding="utf-8")
        section5 = backend.partition("## 5. Tests")[2]
        self.assertIn("TypeScript `x.test.ts` beside `x.ts`", section5)
        readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
        row = next(line for line in readme.splitlines() if line.startswith("| `backend` |"))
        self.assertIn("TypeScript", row)


if __name__ == "__main__":
    unittest.main()
