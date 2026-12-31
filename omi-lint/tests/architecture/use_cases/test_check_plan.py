"""check_plan: a plan may only create files inside the layout (flat source / unmirrored test)."""
import tempfile
import unittest

import helpers  # noqa: F401
from fake_file_source import FakeFileSource
from helpers import make_project

from omi_lint.architecture.use_cases.check_plan import _walks_for, check_plan
from omi_lint.shared.adapters.settings_file import load_config

BASE = {
    "omi-squad/scripts/omi_squad/__init__.py": "",
    "omi-squad/scripts/omi_squad/pipeline/__init__.py": "",
    "omi-squad/scripts/omi_squad/pipeline/use_cases/__init__.py": "",
    "omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py": "",
}


def cfg_for(files, architecture=True, app_path="."):
    tmp = tempfile.mkdtemp()
    config = {"apps": [{"path": app_path, "stack": "plugin"}]}
    if architecture is not None:
        config["architecture"] = architecture
    root = make_project(tmp, config, files)
    cfg = load_config(root)
    cfg._fake_source = FakeFileSource(files, root)
    return cfg


def plan(*bullets, task=1):
    return (f"# Plan\n\n### Task {task}: Alpha\n\n**Depends:** none - **Risk:** low\n\n"
            f"**Files:**\n" + "\n".join(bullets) + "\n")


def findings(plan_text, files=None, architecture=True, repo=None, app_path="."):
    cfg = cfg_for(files or BASE, architecture, app_path)
    return check_plan(cfg, plan_text, cfg._fake_source, repo=repo)


TWO_BASE = {
    **BASE,
    "omi-squad/scripts/harness/__init__.py": "",
    "omi-squad/scripts/harness/claudecode.py": "",
    "omi-squad/scripts/jobs/gate_job.py": "",
}

GO_APP = {"apps": [{"path": ".", "stack": "go"}]}


def go_findings(*bullets):
    tmp = tempfile.mkdtemp()
    root = make_project(tmp, GO_APP, {})
    cfg = load_config(root)
    return check_plan(cfg, plan(*bullets), FakeFileSource({}, root))


class MissingTest(unittest.TestCase):
    def test_go_reports_only_the_module_without_a_test(self):
        found = go_findings(
            "- Create: `internal/orders/usecase/a.go`",
            "- Create: `internal/orders/usecase/b.go`",
            "- Create: `internal/orders/usecase/b_test.go`")
        self.assertEqual([(f[1], f[2]) for f in found], [(
            "internal/orders/usecase/a.go",
            "module without its mirrored test (expected internal/orders/usecase/a_test.go): mirror")])
        self.assertIn("(no test: <reason>)", found[0][3])

    def test_go_note_and_exempt_names_report_nothing(self):
        found = go_findings(
            "- Create: `internal/orders/usecase/a.go` (no test: wiring only)",
            "- Create: `internal/orders/domain/ports.go`",
            "- Create: `internal/orders/domain/doc.go`",
            "- Create: `internal/orders/adapter/postgres/q.sql.go`",
            "- Create: `internal/orders/adapter/postgres/x.pb.go`",
            "- Create: `internal/orders/adapter/postgres/y_gen.go`",
            "- Create: `internal/orders/adapter/postgres/z.gen.go`")
        self.assertEqual(found, [])

    def test_go_empty_reason_still_reports(self):
        found = go_findings("- Create: `internal/orders/usecase/a.go` (no test: )")
        self.assertEqual(len(found), 1)

    def test_note_covers_every_path_of_its_bullet(self):
        found = go_findings(
            "- Create: `internal/orders/usecase/a.go`, `internal/orders/usecase/b.go` (no test: glue)")
        self.assertEqual(found, [])

    def test_go_test_on_disk_is_enough(self):
        tmp = tempfile.mkdtemp()
        files = {"internal/orders/usecase/a_test.go": ""}
        root = make_project(tmp, GO_APP, files)
        found = check_plan(load_config(root), plan("- Create: `internal/orders/usecase/a.go`"),
                           FakeFileSource(files, root))
        self.assertEqual(found, [])

    def test_python_and_plugin_modules(self):
        mod = "omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py"
        want = "omi-squad/tests/pipeline/use_cases/test_dispatch.py"
        found = findings(plan(f"- Create: `{mod}`"))
        self.assertEqual([f[2] for f in found],
                         [f"module without its mirrored test (expected {want}): mirror"])
        self.assertEqual(findings(plan(f"- Create: `{mod}`", f"- Create: `{want}`")), [])
        self.assertEqual(findings(plan(f"- Create: `{mod}` (no test: )"))[0][0], 1)
        self.assertEqual(findings(plan("- Create: `omi-squad/scripts/omi_squad/pipeline/ports.py`")), [])

    def test_plugin_fix_names_the_repo_relative_test(self):
        # Catches: the fix naming `<repo>/...`, a path that leaves the finding when pasted into the plan.
        mod = "omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py"
        want = "omi-squad/tests/pipeline/use_cases/test_dispatch.py"
        files = {f"fw/{rel}": text for rel, text in BASE.items()}
        found = findings(plan(f"- Create: `{mod}`"), files=files, repo="fw", app_path="fw")
        self.assertEqual([f[2] for f in found],
                         [f"module without its mirrored test (expected {want}): mirror"])
        self.assertIn(f"- Create: {want} ", found[0][3])
        self.assertEqual(findings(plan(f"- Create: `{mod}`", f"- Create: `{want}`"),
                                  files=files, repo="fw", app_path="fw"), [])

    def test_python_module_in_a_subfolder_app(self):
        # Catches: an app-relative source compared with project-relative paths, so the asked-for test is refused.
        apps = [{"path": "svc", "stack": "python"}]
        files = {"svc/src/app/__init__.py": ""}
        mod = "src/app/features/orders/domain/order.py"
        want = "tests/orders/domain/test_order.py"

        def found(*bullets):
            return stack_findings(plan(*bullets), apps, files, repo="svc")

        self.assertEqual([(f[1], f[2]) for f in found(f"- Create: `{mod}`")],
                         [(mod, f"module without its mirrored test (expected {want}): mirror")])
        self.assertEqual(found(f"- Create: `{mod}`", f"- Create: `{want}`"), [])
        self.assertEqual(found(f"- Create: `{mod}` (no test: data only)"), [])

    def test_go_platform_module_needs_a_test(self):
        # Catches: internal/platform/ skipped, though review rule 4 applies to every module.
        found = go_findings("- Create: `internal/platform/postgres/pool.go`")
        self.assertEqual([f[2] for f in found], [
            "module without its mirrored test (expected internal/platform/postgres/pool_test.go): mirror"])

    def test_go_declared_layers(self):
        # Catches: a plan placing files by the feature folders in an app with its own table.
        apps = [{"path": ".", "stack": "go",
                 "layers": {"internal/domain": [], "internal/app": ["internal/domain"]},
                 "pure_layers": ["internal/domain"]}]
        tmp = tempfile.mkdtemp()
        root = make_project(tmp, {"apps": apps, "architecture": True}, {})
        cfg = load_config(root)

        def found(*bullets):
            return check_plan(cfg, plan(*bullets), FakeFileSource({}, root))

        self.assertEqual(found("- Create: `internal/domain/a.go`",
                               "- Create: `internal/domain/a_test.go`"), [])
        self.assertEqual([(f[1], f[2].rsplit(": ", 1)[-1]) for f in
                          found("- Create: `internal/helpers/b.go`")],
                         [("internal/helpers/b.go", "flat")])
        self.assertEqual([(f[1], f[2]) for f in found("- Create: `internal/app/a.go`")],
                         [("internal/app/a.go",
                           "module without its mirrored test (expected internal/app/a_test.go): mirror")])
        self.assertEqual(found("- Create: `internal/app/a.go` (no test: glue)"), [])

    def test_module_outside_layer_folders_reports_nothing_new(self):
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/entry/jobs/slot.py`"))
        self.assertEqual(found, [])

    def test_ignored_go_test_is_not_checked(self):
        # Catches: a created test path the settings ignore still reported as unmirrored.
        tmp = tempfile.mkdtemp()
        root = make_project(tmp, {**GO_APP, "ignore": ["internal/orders/usecase/**_test.go"]}, {})
        cfg = load_config(root)
        found = check_plan(cfg, plan("- Create: `internal/orders/usecase/a_test.go`"),
                           FakeFileSource({}, root))
        self.assertEqual(found, [])

    def test_source_that_is_ignored_still_counts_as_created(self):
        # Catches: dropping ignored paths from created_proj before checking the other paths,
        # so an ignored x.go no longer satisfies the mirror rule of x_test.go.
        tmp = tempfile.mkdtemp()
        root = make_project(tmp, {**GO_APP, "ignore": ["internal/orders/usecase/x.go"]}, {})
        cfg = load_config(root)
        found = check_plan(cfg, plan(
            "- Create: `internal/orders/usecase/x.go`",
            "- Create: `internal/orders/usecase/x_test.go`"), FakeFileSource({}, root))
        self.assertEqual(found, [])


class CheckPlan(unittest.TestCase):
    def test_two_package_pair_is_clean(self):
        # Catches (OMI-319): with harness + omi_squad packages, a plan creating
        # omi_squad/pipeline/use_cases/dispatch.py + its mirrored test was refused
        # because the test was mirrored to scripts/harness/.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py`",
            "- Create: `omi-squad/tests/pipeline/use_cases/test_dispatch.py`"), files=TWO_BASE)
        self.assertEqual(found, [])

    def test_created_template_in_a_package_is_not_flat(self):
        # Catches (OMI-441): a created templates/x.md in a package reported flat.
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/templates/x.md`"))
        self.assertEqual(found, [])

    def test_created_source_named_like_a_test_is_a_mirror_finding(self):
        # Catches (OMI-438): entry/jobs/test_counts.py (source) taken for a test or a flat file.
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/entry/jobs/test_counts.py`"))
        self.assertEqual(found, [(1, "omi-squad/scripts/omi_squad/entry/jobs/test_counts.py",
                                  "source file named like a test: mirror",
                                  "rename it: the gate treats this name as a test file")])

    def test_script_folder_create_is_clean(self):
        # Catches (OMI-319): creating scripts/jobs/gate_job.py (a script run by path,
        # no __init__.py) reported flat by check_plan.
        found = findings(plan("- Create: `omi-squad/scripts/jobs/slot_job.py`"), files=TWO_BASE)
        self.assertEqual(found, [])

    def test_script_folder_named_like_another_package_is_not_a_package(self):
        # Catches (F-88): plugin B's scripts/jobs/ (no __init__.py) treated as a package
        # because plugin A has a jobs/ package, so its script was reported flat.
        files = {
            **BASE,
            "omi-a/scripts/jobs/__init__.py": "",
            "omi-b/scripts/jobs/gate_job.py": "",
        }
        found = findings(plan("- Create: `omi-b/scripts/jobs/slot_job.py`"), files=files)
        self.assertEqual(found, [])

    def test_flat_create_is_refused(self):
        # Catches: a Create: of a flat feature file (pipeline/helpers.py) accepted by the plan check.
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`"))
        self.assertEqual(len(found), 1)
        task, path, problem, fix = found[0]
        self.assertEqual((task, path), (1, "omi-squad/scripts/omi_squad/pipeline/helpers.py"))
        self.assertIn("flat", problem)
        self.assertIn("pipeline/{domain,use_cases,adapters}/", fix)

    def test_unmirrored_test_create_is_refused(self):
        # Catches: a Create: of tests/test_misc.py accepted although no misc module exists or is created.
        found = findings(plan("- Create: `omi-squad/tests/test_misc.py`"))
        self.assertEqual(len(found), 1)
        task, path, problem, fix = found[0]
        self.assertEqual((task, path), (1, "omi-squad/tests/test_misc.py"))
        self.assertIn("mirror", problem)
        self.assertEqual(fix, "test one module per file")

    def test_layered_pair_is_clean(self):
        # Catches: a layered source and its mirrored test, both created by one plan, refused.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py`",
            "- Create: `omi-squad/tests/pipeline/use_cases/test_dispatch.py`"))
        self.assertEqual(found, [])

    def test_test_for_existing_source_is_clean(self):
        # Catches: a Create: test refused although its source module already exists on disk.
        found = findings(plan("- Create: `omi-squad/tests/pipeline/use_cases/test_gate.py`"))
        self.assertEqual(found, [])

    def test_modify_lines_are_never_refused(self):
        # Catches (Review Focus): a Modify:/Test: of a flat file or an unmirrored test refused.
        found = findings(plan(
            "- Modify: `omi-squad/scripts/omi_squad/pipeline.py`",
            "- Modify: `omi-squad/tests/test_misc.py`",
            "- Test: `omi-squad/tests/test_misc.py`"))
        self.assertEqual(found, [])

    def test_create_after_other_bullets_is_known(self):
        # Catches: a Create: after a Modify:/Test: bullet of the same Files block never read, so unchecked.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/a.py`",
            "- Modify: `omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py`",
            "- Create: `omi-squad/tests/pipeline/use_cases/test_a.py`"))
        self.assertEqual(found, [])

    def test_misplaced_create_after_other_bullets_is_reported(self):
        # Catches: a flat Create: after a Modify:, Test: or Unaffected: bullet accepted because the block ended.
        for first in ("Modify", "Test", "Unaffected"):
            with self.subTest(first=first):
                found = findings(plan(
                    f"- {first}: `omi-squad/scripts/omi_squad/pipeline/use_cases/gate.py`",
                    "- Create: `omi-squad/scripts/omi_squad/pipeline/a.py`"))
                self.assertEqual([f[1] for f in found], ["omi-squad/scripts/omi_squad/pipeline/a.py"])

    def test_other_bullet_ends_the_files_block(self):
        # Catches: a non-Files bullet (Note:) not ending the Files block, so a later Create: is still read.
        found = findings(plan(
            "- Note: x",
            "- Create: `omi-squad/scripts/omi_squad/pipeline/a.py`"))
        self.assertEqual(found, [])

    def test_task_number_is_reported(self):
        # Catches: a finding in Task 2 blamed on Task 1 (or on no task).
        text = plan("- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` (no test: thin glue)") + \
               plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`", task=2)
        found = findings(text)
        self.assertEqual([f[0] for f in found], [2])

    def test_exempt_creates_are_clean(self):
        # Catches: __init__.py, entry scripts run by path, exempt tests and docs refused.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/__init__.py`",
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/__init__.py`",
            "- Create: `omi-skills/scripts/omi-check.py`",
            "- Create: `omi-squad/tests/helpers.py`",
            "- Create: `docs/guide.md`"))
        self.assertEqual(found, [])

    def test_check_plan_itself_does_not_gate_on_flag(self):
        # Catches: check_plan silently returning [] when called directly on a bad plan.
        # (The flag gates in cli; check_plan(cfg, text) checks whatever cfg it is given.)
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`"),
                         architecture=False)
        self.assertEqual(len(found), 1)

    def test_parenthesised_prose_path_is_not_read(self):
        # Catches: a backticked path inside (...) prose of a Create: line read as a created file
        # (plan_import skips parenthesised text; the flat pipeline.py must not be flagged).
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` "
            "(no test: thin glue; split out of `omi-squad/scripts/omi_squad/pipeline.py`)"))
        self.assertEqual(found, [])

    def test_sentence_prose_after_paths_is_not_read(self):
        # Catches: a backticked path after the first sentence end read as a created file.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` (no test: glue). "
            "It replaces `omi-squad/scripts/omi_squad/pipeline.py` here."))
        self.assertEqual(found, [])

    def test_creates_outside_files_block_are_ignored(self):
        # Catches: a Create: example in a step, or outside any Files: block, checked as a file.
        text = plan("- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` (no test: thin glue)") + \
            "\n- [ ] **Step 1:** run `- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py``\n"
        self.assertEqual(findings(text), [])

    def test_creates_in_code_fences_are_ignored(self):
        # Catches: a Create: example inside a fenced block checked as a created file.
        text = (plan("- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` (no test: thin glue)")
                + "\n```\n- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`\n```\n")
        self.assertEqual(findings(text), [])

    def test_repo_relative_paths_under_subfolder_app(self):
        # Catches (fix-1 F1): plan paths are repo-relative but apps are workspace-relative; with
        # app omi-framework, `omi-squad/tests/test_misc.py` must still be mirror-checked (and its
        # expected source probed under the workspace), and flat paths must be found.
        files = {f"omi-framework/{rel}": text for rel, text in BASE.items()}
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`",
            "- Create: `omi-squad/tests/test_misc.py`",
            "- Create: `omi-squad/tests/pipeline/use_cases/test_gate.py`"),
            files=files, repo="omi-framework", app_path="omi-framework")
        self.assertEqual([f[1] for f in found],
                         ["omi-squad/scripts/omi_squad/pipeline/helpers.py",
                          "omi-squad/tests/test_misc.py"])
        self.assertIn("flat", found[0][2])
        self.assertIn("mirror", found[1][2])
        self.assertEqual(found[1][3], "test one module per file")

    def test_tasks_filter_scopes_multi_repo_plan(self):
        # Catches: a multi-repo plan's per-repo invocation flagging the other repo's task files.
        files = {**BASE, "other/scripts/other_pkg/__init__.py": ""}
        text = plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`") + \
            plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helpers.py`", task=2)
        cfg = cfg_for(files)
        found = check_plan(cfg, text, cfg._fake_source, repo=None, tasks={2})
        self.assertEqual([f[0] for f in found], [2])

    def test_entry_script_under_scripts_is_not_a_package(self):
        # Catches (fix-2 F2): an entry script run by path (scripts/omi-check.py) registered as a
        # package named by the file, with the scripts/ folder as its package folder.
        cfg = cfg_for(BASE)
        packages = _walks_for(cfg, ["omi-skills/scripts/omi-check.py"], cfg._fake_source)[0]
        self.assertNotIn("omi-check.py", packages)

    def test_mirror_fix_names_renamed_test(self):
        # Catches: a candidate source existing for the stem not suggested as the rename target
        # (shared _mirror_fix: one distinct non-test candidate -> rename to its mirrored test).
        files = {**BASE, "omi-squad/scripts/omi_squad/pipeline/domain/misc.py": ""}
        found = findings(plan("- Create: `omi-squad/tests/test_misc.py`"), files=files)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][3],
                         "rename to omi-squad/tests/pipeline/domain/test_misc.py")

    def test_synthetic_app_existing_script_folder_create_is_clean(self):
        # Catches (fix-1 #2, fix-2 #1): the configured app (omi-squad) does not cover
        # repo/, so the synthetic app for repo/ must be built, its walk must see
        # scripts/jobs/ already on disk without __init__.py, and creating a script
        # there is not flat (the walk is built once and reused, keyed by (path, stack)).
        files = {**BASE, "repo/scripts/jobs/gate_job.py": ""}
        found = findings(plan("- Create: `scripts/jobs/slot_job.py`"), files=files,
                         repo="repo", app_path="omi-squad")
        self.assertEqual(found, [])

    def test_script_folder_of_another_plugin_is_a_package_here(self):
        # Catches (fix-2 #2): script folders recorded by bare name made omi-board's
        # scripts/jobs/ look like omi-squad's script folder. With project paths,
        # omi-board/scripts/jobs/x.py (a plan-created folder) is flat.
        files = {
            **BASE,
            "omi-squad/scripts/jobs/gate_job.py": "",
        }
        found = findings(plan("- Create: `omi-board/scripts/jobs/x.py`"), files=files)
        self.assertEqual(len(found), 1)
        self.assertIn("flat", found[0][2])

    def test_entry_script_pair_is_clean(self):
        # Catches (OMI-325): Create: omi-skills/scripts/omi_new.py +
        # Create: omi-skills/tests/test_omi_new.py refused as unmirrored because
        # the top-level test only proposed <pkg>/omi_new.py.
        files = {**BASE, "omi-skills/scripts/omi_skills/__init__.py": ""}
        found = findings(plan(
            "- Create: `omi-skills/scripts/omi_new.py`",
            "- Create: `omi-skills/tests/test_omi_new.py`"), files=files)
        self.assertEqual(found, [])

    def test_created_path_with_a_space_is_reported(self):
        # Catches (OMI-556): a Create: of a flat path with a space skipped, so the bad layout passes unchecked.
        found = findings(plan("- Create: `omi-squad/scripts/omi_squad/pipeline/helper file.py`"))
        self.assertEqual(len(found), 1)
        task, path, problem, fix = found[0]
        self.assertEqual((task, path), (1, "omi-squad/scripts/omi_squad/pipeline/helper file.py"))
        self.assertIn("flat", problem)

    def test_created_path_with_a_space_after_leading_prose_is_reported(self):
        # Catches: a Create:'s first span with a space dropped because leading prose ("new") is not separators.
        found = findings(plan(
            "- Create: new `omi-squad/scripts/omi_squad/pipeline/helper file.py`"))
        self.assertEqual(len(found), 1)
        task, path, problem, fix = found[0]
        self.assertEqual((task, path), (1, "omi-squad/scripts/omi_squad/pipeline/helper file.py"))
        self.assertIn("flat", problem)

    def test_plain_path_after_prose_is_reported(self):
        # Catches: a Create: path without a space after prose dropped (spans without a space keep today's rule).
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` "
            "(no test: glue) then also create `omi-squad/scripts/omi_squad/pipeline/helper.py`"))
        self.assertEqual([(f[1], f[2]) for f in found],
                         [("omi-squad/scripts/omi_squad/pipeline/helper.py",
                           "pipeline file outside a layer folder: flat")])

    def test_spaced_path_after_a_comma_is_reported(self):
        # Catches: a Create: path with a space after a comma (in the path list) not reported as flat.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` (no test: glue), "
            "`omi-squad/scripts/omi_squad/pipeline/helper file.py`"))
        self.assertEqual([(f[1], f[2]) for f in found],
                         [("omi-squad/scripts/omi_squad/pipeline/helper file.py",
                           "pipeline file outside a layer folder: flat")])

    def test_spaced_prose_phrase_after_a_path_is_not_reported(self):
        # Catches: a spaced flat path in the prose after a Create: path read as a created file (it would be
        # reported flat if read), and a spaced path after a skipped prose span read as a created file.
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` "
            "(no test: glue) swap the `omi-squad/scripts/omi_squad/pipeline/helper file.py` here"))
        self.assertEqual(found, [])
        found = findings(plan(
            "- Create: `omi-squad/scripts/omi_squad/pipeline/use_cases/dispatch.py` "
            "(no test: glow), ``, `omi-squad/scripts/omi_squad/pipeline/helper file.py` here"))
        self.assertEqual(found, [])

    def test_plan_created_folder_counts_as_package(self):
        # Catches (fix-1 #3): a folder the plan creates under scripts/ is a package even
        # with no __init__.py line, so a flat file in it is refused as flat.
        found = findings(plan("- Create: `omi-squad/scripts/newpkg/helper.py`"))
        self.assertEqual(len(found), 1)
        self.assertIn("flat", found[0][2])


def stack_findings(plan_text, apps, files=None, repo=None):
    tmp = tempfile.mkdtemp()
    files = files or {}
    root = make_project(tmp, {"apps": apps, "architecture": True}, files)
    cfg = load_config(root)
    return check_plan(cfg, plan_text, FakeFileSource(files, root), repo=repo)


class CheckPlanStacks(unittest.TestCase):
    GO = [{"path": ".", "stack": "go"}]

    def test_go_and_react_flat_refused(self):
        found = stack_findings(plan("- Create: `internal/orders/service.go`"), self.GO)
        self.assertEqual([f[2].endswith(": flat") for f in found], [True])
        found = stack_findings(plan("- Create: `src/features/orders/OrderList.tsx`"),
                               [{"path": ".", "stack": "react"}])
        self.assertEqual([f[2].endswith(": flat") for f in found], [True])

    def test_go_pair_accepted(self):
        found = stack_findings(plan(
            "- Create: `internal/orders/usecase/create_order.go`",
            "- Create: `internal/orders/usecase/create_order_test.go`"), self.GO)
        self.assertEqual(found, [])

    def test_go_test_alone_refused_unless_source_on_disk(self):
        p = plan("- Create: `internal/orders/usecase/create_order_test.go`")
        found = stack_findings(p, self.GO)
        self.assertTrue(found and found[0][2].endswith(": mirror"))
        found = stack_findings(p, self.GO, {"internal/orders/usecase/create_order.go": "package usecase\n"})
        self.assertEqual(found, [])

    def test_go_migrations_home_test_without_source(self):
        # Catches: a planned Go test in the folder above its migrations refused as `mirror`.
        apps = [{"path": ".", "stack": "go", "database": "postgres",
                 "migrations": "database/scripts/migrations"}]
        self.assertEqual(stack_findings(plan("- Create: `database/database_test.go`"), apps), [])
        found = stack_findings(plan(
            "- Create: `database/database_test.go`",
            "- Create: `other/x_test.go`"), apps)
        self.assertEqual([(f[1], f[2].rsplit(": ", 1)[1]) for f in found],
                         [("other/x_test.go", "mirror")])

    def test_app_in_repo(self):
        apps = [{"path": "omi/api", "stack": "go"}]
        found = stack_findings(plan("- Create: `api/internal/orders/service.go`"), apps,
                                {"omi/api/go.mod": "module x\n"}, repo="omi")
        self.assertEqual([f[1] for f in found], ["api/internal/orders/service.go"])

    def test_nested_app_test_names_repo_relative_source(self):
        apps = [{"path": "omi/api", "stack": "go"}]
        found = stack_findings(plan("- Create: `api/internal/orders/usecase/create_order_test.go`"), apps,
                               {"omi/api/go.mod": "module x\n"}, repo="omi")
        self.assertEqual(len(found), 1)
        self.assertIn("api/internal/orders/usecase/create_order.go", found[0][2])
        self.assertIn("create api/internal/orders/usecase/create_order.go", found[0][3])

    def test_python_file_in_a_go_repo_is_still_checked_as_a_plugin(self):
        found = stack_findings(plan("- Create: `omi-board/scripts/omi_board/items/helpers.py`"),
                               [{"path": "api", "stack": "go"}], {"api/go.mod": "module x\n"}, repo="api")
        self.assertEqual([f[2].rsplit(": ", 1)[1] for f in found], ["flat"])

    def test_python_file_in_a_nested_go_app_is_still_checked_as_a_plugin(self):
        found = stack_findings(plan("- Create: `api/scripts/omi_api/items/helpers.py`"),
                               [{"path": "omi/api", "stack": "go"}], {"omi/api/go.mod": "module x\n"},
                               repo="omi")
        self.assertEqual([f[2].rsplit(": ", 1)[1] for f in found], ["flat"])

    def _both_refused(self, apps, files, flat, test, repo=None):
        found = stack_findings(plan(f"- Create: `{flat}`", f"- Create: `{test}`"), apps, files, repo=repo)
        self.assertEqual([(f[1], f[2].rsplit(": ", 1)[1]) for f in found],
                         [(flat, "flat"), (test, "mirror")])

    def test_repo_is_the_react_app(self):
        self._both_refused([{"path": "web", "stack": "react"}], {"web/package.json": "{}"},
                           "src/features/orders/OrderList.tsx", "src/features/orders/model/order.test.ts",
                           repo="web")

    def test_repo_is_the_go_app(self):
        self._both_refused([{"path": "api", "stack": "go"}], {"api/go.mod": "module x\n"},
                           "internal/orders/service.go", "internal/orders/usecase/create_order_test.go",
                           repo="api")

    def test_root_react_app_without_repo(self):
        self._both_refused([{"path": ".", "stack": "react"}], {},
                           "src/features/orders/OrderList.tsx", "src/features/orders/model/order.test.ts")


if __name__ == "__main__":
    unittest.main()
