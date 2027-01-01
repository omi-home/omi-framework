"""check_plan_names: a plan's Create: paths get the layout and naming verdict of the check."""
import tempfile
import unittest

import helpers  # noqa: F401
from fake_file_source import FakeFileSource
from helpers import make_project
from omi_lint.layout.use_cases.check_plan_names import check_plan_names, unregistered
from omi_lint.shared.adapters.file_source import FileSource
from omi_lint.shared.adapters.settings_file import load_config

NEXT_APPS = {"apps": [{"path": "web", "stack": "nextjs"}]}


def setup(tmp, config, files):
    root = make_project(tmp, config, files)
    return load_config(root), FakeFileSource(files, root), root


def plan(*bullets, task=1):
    return (f"# Plan\n\n### Task {task}: Alpha\n\n**Files:**\n"
            + "\n".join(bullets) + "\n")


class CheckPlanNames(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def test_component_naming_in_a_nextjs_app(self):
        cfg, source, _ = setup(self.tmp, NEXT_APPS, {"web/.keep": ""})
        found = check_plan_names(cfg, plan("- Create: `web/src/features/orders/components/orderList.tsx`"), source)
        self.assertEqual([(f[0], f[1], f[2]) for f in found],
                         [(1, "web/src/features/orders/components/orderList.tsx",
                           "'orderList.tsx' is not a PascalCase component (or useHook)")])
        self.assertIn("OrderList.tsx", found[0][3])

    def test_file_outside_the_feature_layout(self):
        cfg, source, _ = setup(self.tmp, NEXT_APPS, {"web/.keep": ""})
        found = check_plan_names(cfg, plan("- Create: `web/src/helpers/x.ts`"), source)
        self.assertEqual([(f[0], f[1], f[2]) for f in found],
                         [(1, "web/src/helpers/x.ts", "outside the feature layout")])

    def test_migrations_ignored_other_tasks_other_exts_and_database_apps(self):
        config = {"apps": [
            {"path": "api", "stack": "go", "migrations": "migrations"},
            {"path": "web", "stack": "nextjs"},
            {"path": "db", "stack": "database", "database": "postgres", "migrations": "*/tables"},
        ], "ignore": ["web/legacy/**"]}
        files = {"api/.keep": "", "web/.keep": "", "db/.keep": ""}
        cfg, source, _ = setup(self.tmp, config, files)
        cases = [
            ("a file in the app's migrations", "- Create: `api/migrations/a.go`"),
            ("an ignored path", "- Create: `web/legacy/x/A.tsx`"),
            ("an extension not in the stack's exts", "- Create: `web/src/helpers/x.md`"),
            ("a file of a database app", "- Create: `db/public/tables/a.sql`"),
            ("a file of a database app outside migrations", "- Create: `db/public/views/a.sql`"),
        ]
        for label, bullet in cases:
            with self.subTest(label):
                self.assertEqual(check_plan_names(cfg, plan(bullet), source), [])
                self.assertEqual(unregistered(cfg, plan(bullet), source), [])
        multi = plan("- Create: `web/src/helpers/x.ts`", task=1) + "\n" + plan(
            "- Create: `web/src/helpers/y.ts`", task=2)
        self.assertEqual([f[1] for f in check_plan_names(cfg, multi, source, tasks={1})],
                         ["web/src/helpers/x.ts"])
        self.assertEqual(unregistered(cfg, multi, source, tasks={1}), [])

    def test_bad_new_folder_is_reported_once_for_the_plan(self):
        cfg, source, _ = setup(self.tmp, NEXT_APPS, {"web/.keep": ""})
        text = plan("- Create: `web/src/features/orders/Bad_Folder/OrderList.tsx`",
                    "- Create: `web/src/features/orders/Bad_Folder/ItemList.tsx`")
        found = check_plan_names(cfg, text, source)
        self.assertEqual([(f[0], f[1], f[2]) for f in found],
                         [(1, "web/src/features/orders/Bad_Folder/OrderList.tsx",
                           "folder 'Bad_Folder' is not kebab-case")])

    def test_bad_folder_already_on_disk_is_not_reported(self):
        files = {"web/src/features/orders/Bad_Folder/Existing.tsx": ""}
        cfg, source, _ = setup(self.tmp, NEXT_APPS, files)
        text = plan("- Create: `web/src/features/orders/Bad_Folder/OrderList.tsx`")
        self.assertEqual(check_plan_names(cfg, text, source), [])

    def test_path_in_no_app_is_unregistered(self):
        cfg, source, _ = setup(self.tmp, NEXT_APPS, {"web/.keep": ""})
        text = (plan("- Create: `newapp/src/a.ts`", task=1) + "\n"
                + plan("- Create: `newapp/src/a.ts`", task=2))
        self.assertEqual(check_plan_names(cfg, text, source), [])
        self.assertEqual(unregistered(cfg, text, source), ["newapp/src/a.ts"])

    def test_non_code_path_and_ignored_path_are_not_unregistered(self):
        config = {**NEXT_APPS, "ignore": ["newapp/**"]}
        cfg, source, _ = setup(self.tmp, config, {"web/.keep": ""})
        for bullet in ("- Create: `docs/x.md`", "- Create: `newapp/src/a.ts`"):
            with self.subTest(bullet):
                text = plan(bullet)
                self.assertEqual(check_plan_names(cfg, text, source), [])
                self.assertEqual(unregistered(cfg, text, source), [])

    def test_an_ignored_dir_in_a_go_app_gives_nothing(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}]}, {"api/go.mod": "module m\n"})
        cfg = load_config(root)
        self.assertEqual(check_plan_names(cfg, plan("- Create: `api/build/gen.go`"), FileSource()), [])
        self.assertEqual(unregistered(cfg, plan("- Create: `api/build/gen.go`"), FileSource()), [])

    def test_the_longest_registered_app_holds_the_path(self):
        config = {"apps": [{"path": ".", "stack": "go"}, {"path": "web", "stack": "nextjs"}]}
        files = {"go.mod": "module m\n", "web/.keep": ""}
        cfg, source, _ = setup(self.tmp, config, files)
        found = check_plan_names(cfg, plan("- Create: `web/src/features/a/components/orderList.tsx`"), source)
        self.assertEqual([f[2] for f in found], ["'orderList.tsx' is not a PascalCase component (or useHook)"])


if __name__ == "__main__":
    unittest.main()
