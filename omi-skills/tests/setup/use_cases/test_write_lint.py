"""write_lint use case over fakes: new app, own config, second run, stack without a linter."""
import copy
import unittest
from pathlib import PurePosixPath

from helpers import SCRIPTS  # noqa: F401
from omi_skills.setup.use_cases.write_lint import write_lint

ROOT = PurePosixPath("/p")
FILES = {
    "go": {".golangci.yml": "version: \"2\"\n# c\nlinters:\n  enable:\n    - depguard\n"
           "  # database/sql\n  files: [\"**/internal/*/domain/**\", \"**/internal/*/usecase/**\"]\n"},
    "react": {"eslint.omi.mjs": "export default [];\n", "eslint.config.mjs": "import omi from './eslint.omi.mjs';\n"},
    "typescript": {"eslint.omi.mjs": "export default [];\n", "eslint.config.mjs": "import omi from './ts.omi.mjs';\n"},
}


class FakeTemplates:
    def __init__(self, disk):
        self.disk = disk

    def lint(self, stack):
        return FILES["react" if stack == "nextjs" else stack]


class FakeFiles:
    def __init__(self, disk):
        self.disk = disk

    def present(self, path):
        return str(path) in self.disk

    def read(self, path):
        return self.disk[str(path)]

    def write(self, path, text):
        self.disk[str(path)] = text


class FakeSettings:
    def __init__(self, apps, architecture=True):
        self.data = {"version": 1, "skills": {"apps": apps, "architecture": architecture}}
        self.saves = 0

    def read(self, root):
        return copy.deepcopy(self.data)

    def save(self, root, data):
        self.data = copy.deepcopy(data)
        self.saves += 1


class WriteLint(unittest.TestCase):
    def test_new_go_app_gets_config_and_lint_once(self):
        # Catches: no config written, or the command added twice on a second run.
        disk, settings = {}, FakeSettings([{"path": "api", "stack": "go", "verify": ["go test ./..."]}])
        lines = write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual(disk, {"/p/api/.golangci.yml": FILES["go"][".golangci.yml"]})
        app = settings.data["skills"]["apps"][0]
        self.assertEqual((app["verify"], app["lint"]), (["go test ./..."], ["golangci-lint run ./..."]))
        self.assertIn("added golangci-lint run ./... to lint of api", lines)
        before, saves = copy.deepcopy(settings.data), settings.saves
        write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual((settings.data, settings.saves), (before, saves))
        self.assertEqual(len(disk), 1)

    def test_own_go_config_is_untouched(self):
        # Catches: an existing linter config overwritten.
        disk = {"/p/api/.golangci.yaml": "mine\n"}
        write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), FakeSettings([{"path": "api", "stack": "go"}]))
        self.assertEqual(disk, {"/p/api/.golangci.yaml": "mine\n"})

    def test_own_go_config_without_globs_says_what_to_add(self):
        # Catches: library rules silently missing; the config changed.
        for name in (".golangci.yml", ".golangci.toml"):
            with self.subTest(name=name):
                disk = {f"/p/api/{name}": "mine\n"}
                lines = write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk),
                                   FakeSettings([{"path": "api", "stack": "go"}]))
                self.assertEqual(disk, {f"/p/api/{name}": "mine\n"})
                text = "\n".join(lines)
                tail = FILES["go"][".golangci.yml"].split("linters:", 1)[1]
                self.assertIn(f"add to api/{name} (merge into its linters section, as YAML):\nlinters:" + tail.rstrip("\n"), text)
                for want in ("depguard", "**/internal/*/domain/**", "**/internal/*/usecase/**", "database/sql"):
                    self.assertIn(want, text)

    def test_own_go_config_with_both_globs_gets_no_add_lines(self):
        disk = {"/p/api/.golangci.yml": 'x: ["**/internal/*/domain/**", "**/internal/*/usecase/**"]\n'}
        lines = write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), FakeSettings([{"path": "api", "stack": "go"}]))
        self.assertFalse(any(line.startswith("add to") for line in lines))

    def test_own_eslint_config_is_untouched_and_lines_say_what_to_add(self):
        # Catches: eslint.config.* replaced; the user left without the import line.
        disk = {"/p/web/eslint.config.js": "export default [];\n"}
        settings = FakeSettings([{"path": "web", "stack": "react"}])
        lines = write_lint(ROOT, "web", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual(disk["/p/web/eslint.config.js"], "export default [];\n")
        self.assertNotIn("/p/web/eslint.config.mjs", disk)
        self.assertEqual(disk["/p/web/eslint.omi.mjs"], FILES["react"]["eslint.omi.mjs"])
        text = "\n".join(lines)
        self.assertIn('import omi from "./eslint.omi.mjs";', text)
        self.assertIn("...omi", text)
        self.assertEqual(settings.data["skills"]["apps"][0]["lint"], ["npx --no-install eslint ."])

    def test_new_web_app_gets_both_files_and_a_second_run_is_silent_on_disk(self):
        disk, settings = {}, FakeSettings([{"path": ".", "stack": "nextjs"}])
        write_lint(ROOT, ".", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual(set(disk), {"/p/eslint.omi.mjs", "/p/eslint.config.mjs"})
        before = dict(disk)
        lines = write_lint(ROOT, ".", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual(disk, before)
        self.assertNotIn("...omi", "\n".join(lines))  # the config already holds the import

    def test_new_typescript_app_gets_both_files_command_and_install_line(self):
        # Catches: the API stack missing its linter configs, lint command or install hint.
        disk, settings = {}, FakeSettings([{"path": "api", "stack": "typescript"}])
        lines = write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual(set(disk), {"/p/api/eslint.omi.mjs", "/p/api/eslint.config.mjs"})
        self.assertEqual(disk["/p/api/eslint.omi.mjs"], FILES["typescript"]["eslint.omi.mjs"])
        self.assertEqual(disk["/p/api/eslint.config.mjs"], FILES["typescript"]["eslint.config.mjs"])
        self.assertEqual(settings.data["skills"]["apps"][0]["lint"], ["npx --no-install eslint ."])
        self.assertIn("added npx --no-install eslint . to lint of api", lines)
        self.assertIn("install if missing: npm install --save-dev eslint @eslint/js typescript-eslint", lines)

    def test_own_typescript_eslint_config_gets_only_the_omi_file_and_two_lines(self):
        # Catches: an existing ESLint config overwritten, or the import/spread lines omitted.
        disk = {"/p/api/eslint.config.mjs": "export default [];\n"}
        settings = FakeSettings([{"path": "api", "stack": "typescript"}])
        lines = write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual(disk["/p/api/eslint.config.mjs"], "export default [];\n")
        self.assertEqual(set(disk), {"/p/api/eslint.config.mjs", "/p/api/eslint.omi.mjs"})
        self.assertEqual(disk["/p/api/eslint.omi.mjs"], FILES["typescript"]["eslint.omi.mjs"])
        self.assertEqual(lines[:3], ["created api/eslint.omi.mjs", "kept api/eslint.config.mjs",
                                     'add to api/eslint.config.mjs: import omi from "./eslint.omi.mjs";'])
        self.assertEqual(lines[3], "and spread the array into the exported config, last: ...omi")

    def test_command_in_verify_is_moved_to_lint(self):
        # Catches: the linter running twice, a second run duplicating it, or the entry's paths lost.
        command = "golangci-lint run ./..."
        for entry, moved in ((command, command),
                             ({"run": command, "paths": ["x"]}, {"run": command, "paths": ["x"]}),
                             ({"run": command, "coverage": "c.out"}, {"run": command})):
            with self.subTest(entry=entry):
                settings = FakeSettings([{"path": "api", "stack": "go", "verify": ["go test ./...", entry]}])
                lines = write_lint(ROOT, "api", FakeTemplates({}), FakeFiles({}), settings)
                app = settings.data["skills"]["apps"][0]
                self.assertEqual((app["verify"], app["lint"]), (["go test ./..."], [moved]))
                self.assertIn(f"moved {command} from verify to lint of api", lines)
                self.assertFalse(any(line.startswith("added ") for line in lines))
                write_lint(ROOT, "api", FakeTemplates({}), FakeFiles({}), settings)
                self.assertEqual((settings.data["skills"]["apps"][0], settings.saves), (app, 1))

    def test_command_in_both_lists_is_removed_from_verify_only(self):
        command = "golangci-lint run ./..."
        settings = FakeSettings([{"path": "api", "stack": "go", "verify": [command], "lint": [command]}])
        lines = write_lint(ROOT, "api", FakeTemplates({}), FakeFiles({}), settings)
        app = settings.data["skills"]["apps"][0]
        self.assertEqual((app["verify"], app["lint"]), ([], [command]))
        self.assertIn(f"moved {command} from verify to lint of api", lines)

    def test_command_given_as_object_in_lint_counts_as_present(self):
        settings = FakeSettings([{"path": "api", "stack": "go", "lint": [{"run": "golangci-lint run ./..."}]}])
        write_lint(ROOT, "api", FakeTemplates({}), FakeFiles({}), settings)
        self.assertEqual(settings.saves, 0)

    def test_longer_command_holding_the_linter_stays_in_verify(self):
        longer = "golangci-lint run ./... && go test ./..."
        settings = FakeSettings([{"path": "api", "stack": "go", "verify": [longer]}])
        write_lint(ROOT, "api", FakeTemplates({}), FakeFiles({}), settings)
        app = settings.data["skills"]["apps"][0]
        self.assertEqual((app["verify"], app["lint"]), ([longer], ["golangci-lint run ./..."]))

    def test_legacy_eslint_config_gets_only_the_omi_file(self):
        # Catches: an eslint.config.mjs written beside an .eslintrc, which eslint 9 would then use alone.
        for name, text in ((".eslintrc.json", "{}"), ("package.json", '{"eslintConfig": {}}')):
            with self.subTest(name=name):
                disk = {f"/p/web/{name}": text}
                lines = write_lint(ROOT, "web", FakeTemplates(disk), FakeFiles(disk), FakeSettings([{"path": "web", "stack": "nextjs"}]))
                self.assertEqual(set(disk), {f"/p/web/{name}", "/p/web/eslint.omi.mjs"})
                self.assertEqual(disk[f"/p/web/{name}"], text)
                self.assertIn("eslint.config.*", "\n".join(lines))
                self.assertIn("...omi", "\n".join(lines))

    def test_package_json_without_eslint_config_is_no_config(self):
        disk = {"/p/web/package.json": "{}"}
        write_lint(ROOT, "web", FakeTemplates(disk), FakeFiles(disk), FakeSettings([{"path": "web", "stack": "react"}]))
        self.assertIn("/p/web/eslint.config.mjs", disk)

    def test_architecture_off_writes_nothing(self):
        # Catches: layer rules and a failing lint command forced on a project that has them off.
        disk, settings = {}, FakeSettings([{"path": "api", "stack": "go"}], architecture=False)
        with self.assertRaisesRegex(ValueError, "architecture rules are off"):
            write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), settings)
        self.assertEqual((disk, settings.saves), ({}, 0))

    def test_app_with_layers_is_refused_before_any_write(self):
        # Catches: the feature-layout linter template written into an app that declares its own layers,
        # including a broken empty/null table that only a presence check refuses.
        for layers in ({"internal/domain": []}, {}, None):
            with self.subTest(layers=layers):
                disk, settings = {}, FakeSettings([{"path": "api", "stack": "go", "layers": layers}])
                with self.assertRaisesRegex(
                        ValueError, r"^app 'api' declares its own layers; the template is for the feature layout$"):
                    write_lint(ROOT, "api", FakeTemplates(disk), FakeFiles(disk), settings)
                self.assertEqual((disk, settings.saves), ({}, 0))

    def test_stack_without_linter_and_unknown_app_are_errors(self):
        settings = FakeSettings([{"path": "api", "stack": "python"}])
        with self.assertRaisesRegex(ValueError, "stack python has no linter config \\(go, react, nextjs and typescript have\\)"):
            write_lint(ROOT, "api", FakeTemplates({}), FakeFiles({}), settings)
        with self.assertRaisesRegex(ValueError, "no app"):
            write_lint(ROOT, "nope", FakeTemplates({}), FakeFiles({}), settings)


if __name__ == "__main__":
    unittest.main()
