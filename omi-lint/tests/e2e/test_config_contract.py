"""The two config readers (omi_skills, omi_lint) accept and refuse the same settings."""
import json
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from helpers import SCRIPTS, make_project

# omi_lint is already on sys.path via helpers (omi-lint/scripts); omi_skills lives beside it.
_SKILLS_SCRIPTS = SCRIPTS.parent.parent / "omi-skills" / "scripts"
if str(_SKILLS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILLS_SCRIPTS))

STACK_DIRS = {
    "go": ("go.mod", "module example.com/x\n"),
    "python": ("pyproject.toml", "[project]\nname = 'x'\n"),
    "dotnet": ("Shop.csproj", "<Project></Project>\n"),
    "react": ("package.json", '{"dependencies": {"react": "1"}}\n'),
    "nextjs": ("package.json", '{"dependencies": {"next": "1"}}\n'),
    "plugin": ("scripts/x.py", ""),
    "database": ("public/tables/x.sql", "CREATE TABLE x (id int);"),
}


def full_of(cfg):
    """Every parsed field but the root path, so a reader dropping layers/verify cannot hide."""
    if cfg is None:
        return None
    return {
        "apps": [asdict(a) for a in cfg.apps],
        "verify": list(cfg.verify),
        "ignore": list(cfg.ignore),
        "mode": cfg.mode,
        "architecture": cfg.architecture,
        "source": cfg.source,
    }


def read_with(loader, error_type, root):
    try:
        return ("ok", full_of(loader(root)))
    except error_type as e:
        return ("err", str(e))


class ConfigContract(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def both(self, root):
        from omi_lint.shared.adapters.settings_file import load_config as load_lint
        from omi_lint.shared.domain.config import ConfigError as LintError
        from omi_skills.shared.adapters.settings_file import load_config as load_skills
        from omi_skills.shared.domain.config import ConfigError as SkillsError
        a = read_with(load_skills, SkillsError, root)
        b = read_with(load_lint, LintError, root)
        return a, b

    def assert_same(self, root, label):
        a, b = self.both(root)
        with self.subTest(sample=label):
            if a[0] == "ok":
                self.assertEqual(b[0], "ok",
                                 f"skills accepted but lint refused ({label}):\n skills={a}\n lint={b}")
                self.assertEqual(a[1], b[1],
                                 f"parsed settings differ ({label}):\n skills={a[1]}\n lint={b[1]}")
            else:
                self.assertEqual(b[0], "err",
                                 f"skills refused but lint accepted ({label}):\n skills={a}\n lint={b}")
                self.assertEqual(a[1], b[1],
                                 f"error text differs ({label}):\n skills={a[1]}\n lint={b[1]}")

    def test_every_stack(self):
        # Catches: one reader knowing a stack the other does not, or defaulting its migrations differently.
        apps, files = [], {}
        for i, stack in enumerate(STACK_DIRS):
            path = f"app{i}"
            rel, text = STACK_DIRS[stack]
            files[f"{path}/{rel}"] = text
            app = {"path": path, "stack": stack}
            if stack == "database":
                app["database"] = "postgres"
            elif stack in ("go", "python", "dotnet"):
                app["database"] = "postgres"
            apps.append(app)
        root = make_project(self.tmp, {"apps": apps}, files)
        self.assert_same(root, "every stack")

    def test_layers_pure_layers_and_both_verify_forms(self):
        # Catches: one reader dropping or parsing `layers`, `pure_layers` or a verify entry
        # (plain string or {"run", "paths"}) differently from the other.
        cfg = {
            "apps": [{"path": "api", "stack": "go", "database": "postgres",
                      "layers": {"internal/domain": [], "internal/app": ["internal/domain"],
                                 "internal/store": ["internal/app", "internal/domain"]},
                      "pure_layers": ["internal/domain"],
                      "verify": ["go test ./...", {"run": "go test ./legacy/...", "paths": ["legacy"]}]}],
            "verify": ["make lint", {"run": "make slow", "paths": ["slow"]}],
        }
        root = make_project(self.tmp, cfg, {"api/go.mod": "module example.com/x\n"})
        self.assert_same(root, "layers, pure_layers, both verify forms")

    def test_layers_below_the_app_but_cmd(self):
        # Catches: one reader refusing a contracts/ layer, or accepting cmd/api as a layer.
        good = {"apps": [{"path": "api", "stack": "go",
                          "layers": {"contracts": [], "internal/app": ["contracts"]}}]}
        root = make_project(self.tmp, good, {"api/go.mod": "module example.com/x\n"})
        self.assert_same(root, "contracts layer")
        a, _ = self.both(root)
        self.assertEqual(a[0], "ok", a)
        sub = Path(self.tmp) / "cmd_entry"
        bad = {"apps": [{"path": "api", "stack": "go", "layers": {"cmd/api": []}}]}
        root = make_project(str(sub), bad, {"api/go.mod": "module example.com/x\n"})
        self.assert_same(root, "cmd/api layer")
        a, _ = self.both(root)
        self.assertEqual(a, ("err", ".omi/omi-setting.json: skills.apps[0]: "
                                   "layer 'cmd/api' is the entry, not a layer"))

    def test_lint_and_coverage(self):
        # Catches: one reader dropping `lint` or `coverage`, or refusing them with other words.
        def one(**keys):
            return {"apps": [{"path": "api", "stack": "go", **keys}]}
        coverage = {"run": "go test -coverprofile=coverage.out ./...", "coverage": "coverage.out"}
        refused = "'verify' entry 1: 'coverage' must be a relative path without '..'"
        samples = {
            "lint in both forms": (one(lint=["go vet ./...", {"run": "make lint", "paths": ["x"]}]), None),
            "lint not list": (one(lint="go vet ./..."), "'lint' must be a list of strings"),
            "lint object without run": (one(lint=[{"paths": ["x"]}]), "'lint' entry 1 needs a non-empty 'run'"),
            "lint object with dotdot path": (one(lint=[{"run": "x", "paths": ["../y"]}]),
                                             "'lint' entry 1: path '../y' must be relative without '..'"),
            "coverage in verify": (one(verify=[coverage]), None),
            "coverage with dotdot": (one(verify=[{"run": "t", "coverage": "a/../../c.out"}]), refused),
            "coverage absolute": (one(verify=[{"run": "t", "coverage": "/c.out"}]), refused),
            "coverage on a drive": (one(verify=[{"run": "t", "coverage": "C:\\c.out"}]), refused),
            "coverage with backslash dotdot": (one(verify=[{"run": "t", "coverage": "..\\c.out"}]), refused),
            "coverage empty": (one(verify=[{"run": "t", "coverage": " "}]), refused),
            "coverage not a string": (one(verify=[{"run": "t", "coverage": 1}]), refused),
            "coverage in lint": (one(lint=[{"run": "x", "coverage": "c.out"}]),
                                 "'lint' entry 1: 'coverage' belongs in 'verify'"),
        }
        for label, (cfg, error) in samples.items():
            sub = Path(self.tmp) / label.replace(" ", "_")
            root = make_project(str(sub), cfg, {"api/go.mod": "module x\n"})
            self.assert_same(root, label)
            a, _ = self.both(root)
            with self.subTest(expected=label):
                if error is None:
                    self.assertEqual(a[0], "ok", a)
                else:
                    self.assertEqual(a, ("err", f".omi/omi-setting.json: skills.apps[0]: {error}"))

    def test_coverage_in_the_top_level_verify(self):
        # Catches: a `coverage` the gate never reads being accepted without a word.
        cfg = {"apps": [], "verify": ["make lint", {"run": "make test", "coverage": "c.out"}]}
        root = make_project(self.tmp, cfg, {})
        self.assert_same(root, "coverage in the top-level verify")
        a, _ = self.both(root)
        self.assertEqual(a, ("err", ".omi/omi-setting.json: skills: 'verify' entry 2: "
                                    "'coverage' belongs in an app's 'verify'"))

    def test_empty_apps(self):
        # Catches: an empty `apps` list loading in one reader and refusing in the other.
        root = make_project(self.tmp, {"apps": [], "architecture": True}, {})
        self.assert_same(root, "empty apps")

    def test_legacy_file(self):
        # Catches: the legacy .omi-skills.json being read by one plugin and ignored by the other.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}]},
                            {"api/go.mod": "module x\n"}, legacy=True)
        self.assert_same(root, "legacy")

    def test_invalid_values(self):
        # Catches: an invalid value passing in one reader, or the two errors naming different things.
        samples = {
            "apps not a list": ({"apps": "api"}, {"api/go.mod": "module x\n"}),
            "unknown stack": ({"apps": [{"path": "api", "stack": "rust"}]}, {"api/x": ""}),
            "unknown database": ({"apps": [{"path": "api", "stack": "go", "database": "oracle"}]}, {"api/x": ""}),
            "missing path": ({"apps": [{"stack": "go"}]}, {"api/x": ""}),
            "path not a folder": ({"apps": [{"path": "ghost", "stack": "go"}]}, {"api/x": ""}),
            "database project without postgres": ({"apps": [{"path": "db", "stack": "database"}]},
                                                    {"db/public/tables/x.sql": "CREATE TABLE x (id int);"}),
            "architecture not bool": ({"apps": [{"path": "api", "stack": "go"}], "architecture": "yes"},
                                          {"api/go.mod": "module x\n"}),
            "mode unknown": ({"apps": [{"path": "api", "stack": "go"}], "mode": "yolo"},
                                   {"api/go.mod": "module x\n"}),
            "verify not list": ({"apps": [{"path": "api", "stack": "go", "verify": "go test ./..."}]},
                                     {"api/go.mod": "module x\n"}),
            "ignore not list": ({"apps": [{"path": "api", "stack": "go"}], "ignore": "api/**"},
                                     {"api/go.mod": "module x\n"}),
            "verify object without run": ({"apps": [{"path": "api", "stack": "go"}],
                                            "verify": [{"paths": ["api"]}]},
                                           {"api/go.mod": "module x\n"}),
            "verify object with dotdot path": ({"apps": [{"path": "api", "stack": "go"}],
                                                 "verify": [{"run": "make x", "paths": ["../evil"]}]},
                                                {"api/go.mod": "module x\n"}),
            "broken layers": ({"apps": [{"path": "api", "stack": "go",
                                          "layers": {"internal/domain": ["internal/store"]}}]},
                               {"api/go.mod": "module x\n"}),
            "layers on non-go": ({"apps": [{"path": "web", "stack": "react",
                                            "layers": {"internal/domain": []}}]},
                                  {"web/package.json": '{"dependencies": {"react": "1"}}\n'}),
            "pure_layers without layers": ({"apps": [{"path": "api", "stack": "go",
                                                       "pure_layers": ["internal/domain"]}]},
                                            {"api/go.mod": "module x\n"}),
            "skills not object": ({"apps": []}, {"api/x": ""}),
        }
        for label, (cfg, files) in samples.items():
            with self.subTest(sample=label):
                sub = Path(self.tmp) / label.replace(" ", "_").replace("/", "_")
                root = make_project(str(sub), cfg, files)
                if label == "skills not object":
                    (root / ".omi/omi-setting.json").write_text(
                        json.dumps({"version": 1, "skills": [1]}), encoding="utf-8")
                self.assert_same(root, label)

    def test_invalid_json_and_unsupported_version(self):
        # Catches: broken JSON or a future version loading (or erroring differently) in one reader.
        broken = Path(self.tmp) / "broken"
        broken.mkdir(parents=True)
        root = make_project(str(broken), {"apps": []}, {})
        (root / ".omi/omi-setting.json").write_text("{not json", encoding="utf-8")
        self.assert_same(root, "invalid json")
        future = Path(self.tmp) / "future"
        future.mkdir(parents=True)
        root = make_project(str(future), {"apps": []}, {})
        (root / ".omi/omi-setting.json").write_text(
            json.dumps({"version": 99, "skills": {"apps": []}}), encoding="utf-8")
        self.assert_same(root, "unsupported version")

    def test_no_config_is_none_in_both(self):
        # Catches: no config being an error in one reader and silence in the other.
        root = make_project(self.tmp, None, {"main.go": ""})
        a, b = self.both(root)
        self.assertEqual((a, b), (("ok", None), ("ok", None)))


if __name__ == "__main__":
    unittest.main()
