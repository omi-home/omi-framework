"""omi_lint.shared.domain.config / shared.adapters.settings_file: `.omi/omi-setting.json` section `skills`, legacy `.omi-skills.json` fallback."""
import tempfile
import unittest

from helpers import make_project
from omi_lint.shared.domain.config import Command, ConfigError
from omi_lint.shared.adapters.settings_file import load_config, state_dir


class Config(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_reads_skills_section(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go", "verify": ["go test ./..."]}]},
                            {"api/go.mod": ""})
        cfg = load_config(root)
        self.assertEqual(cfg.source, ".omi/omi-setting.json")
        self.assertEqual(cfg.apps[0].verify, ["go test ./..."])
        self.assertEqual(state_dir(root), root / ".omi" / "state")

    def test_legacy_file_still_read(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}]}, {"api/go.mod": ""}, legacy=True)
        self.assertEqual(load_config(root).source, ".omi-skills.json")
        self.assertEqual(state_dir(root), root / ".omi-skills")

    def test_new_file_wins_over_legacy(self):
        # Catches: a half-migrated workspace reading the old file and writing old state.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}]}, {"api/go.mod": "", "web/x": ""})
        (root / ".omi-skills.json").write_text('{"apps": [{"path": "web", "stack": "react"}]}', encoding="utf-8")
        self.assertEqual(load_config(root).apps[0].path, "api")
        self.assertEqual(state_dir(root), root / ".omi" / "state")

    def test_settings_without_skills_is_not_opted_in(self):
        # Catches: a squad/board-only workspace treated as an invalid omi-skills config.
        root = make_project(self.tmp, '{"version": 1, "squad": {"maxParallel": 2}}', {})
        self.assertIsNone(load_config(root))

    def test_errors_name_the_file_and_section(self):
        root = make_project(self.tmp, {"apps": [{"path": "nope", "stack": "go"}]}, {})
        with self.assertRaisesRegex(ConfigError, r"^\.omi/omi-setting\.json: skills\.apps\[0\]: path 'nope'"):
            load_config(root)

    def test_bad_version_and_bad_app_verify(self):
        root = make_project(self.tmp, '{"version": 2, "skills": {"apps": [{"path": ".", "stack": "go"}]}}', {})
        with self.assertRaisesRegex(ConfigError, r"version 2 is not supported"):
            load_config(root)
        root2 = make_project(tempfile.mkdtemp(dir=self.tmp),
                             {"apps": [{"path": ".", "stack": "go", "verify": "go test"}]}, {})
        with self.assertRaisesRegex(ConfigError, r"skills\.apps\[0\]: 'verify' must be a list of strings"):
            load_config(root2)

    def test_verify_object_entries_become_commands(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go", "verify": [
            "go vet ./...", {"run": "go test ./...", "paths": ["orders", "./shared/"]}]}]}, {"api/go.mod": ""})
        cfg = load_config(root)
        self.assertEqual(cfg.apps[0].verify, ["go vet ./...", "go test ./..."])

    def test_lint_entries_become_commands_with_their_paths(self):
        # Catches: `lint` ignored, its paths lost, or a coverage entry changing `verify`.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go",
                            "verify": [{"run": "go test ./...", "coverage": "coverage.out"}],
                            "lint": ["go vet ./...", {"run": "make lint", "paths": ["orders"]}]}]},
                            {"api/go.mod": ""})
        app = load_config(root).apps[0]
        self.assertEqual(app.lint, [Command("go vet ./...", ()), Command("make lint", ("orders",))])
        self.assertEqual(app.verify, ["go test ./..."])

    def test_lint_defaults_to_empty(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}]}, {"api/go.mod": ""})
        self.assertEqual(load_config(root).apps[0].lint, [])

    def test_top_level_verify_accepts_objects(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}],
                                       "verify": [{"run": "make test", "paths": ["api"]}, "make lint"]},
                            {"api/go.mod": ""})
        self.assertEqual(load_config(root).verify, ["make test", "make lint"])

    def test_architecture_defaults_false_and_true_reads(self):
        # Catches: skills.architecture ignored, or a non-bool accepted as a flag.
        for raw, expected in ((None, False), (True, True), (False, False)):
            with self.subTest(raw=raw):
                config = {"apps": [{"path": ".", "stack": "go"}]}
                if raw is not None:
                    config["architecture"] = raw
                root = make_project(tempfile.mkdtemp(dir=self.tmp), config, {})
                self.assertIs(load_config(root).architecture, expected)

    def test_non_bool_architecture_is_a_config_error(self):
        # Catches: `"architecture": "yes"` truthy-checked instead of refused by name.
        root = make_project(tempfile.mkdtemp(dir=self.tmp),
                            {"apps": [{"path": ".", "stack": "go"}], "architecture": "yes"}, {})
        with self.assertRaisesRegex(ConfigError, r"skills\.architecture"):
            load_config(root)

    def test_verify_object_errors(self):
        cases = [
            ({"paths": ["a"]}, r"skills\.apps\[0\]: 'verify' entry 1 needs a non-empty 'run'"),
            ({"run": "", "paths": ["a"]}, r"skills\.apps\[0\]: 'verify' entry 1 needs a non-empty 'run'"),
            ({"run": "t", "paths": "a"}, r"'verify' entry 1: 'paths' must be a list of non-empty strings"),
            ({"run": "t", "paths": [""]}, r"'verify' entry 1: 'paths' must be a list of non-empty strings"),
            ({"run": "t", "paths": ["/abs"]}, r"'verify' entry 1: path '/abs' must be relative without '\.\.'"),
            ({"run": "t", "paths": ["a/../b"]}, r"'verify' entry 1: path 'a/\.\./b' must be relative without '\.\.'"),
            (42, r"'verify' entry 1 must be a string or an object"),
        ]
        for entry, message in cases:
            with self.subTest(entry=entry):
                root = make_project(tempfile.mkdtemp(dir=self.tmp),
                                    {"apps": [{"path": ".", "stack": "go", "verify": [entry]}]}, {})
                with self.assertRaisesRegex(ConfigError, message):
                    load_config(root)


if __name__ == "__main__":
    unittest.main()
