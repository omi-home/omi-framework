"""The two config readers (omi_skills, omi_lint) accept and refuse the same settings."""
import json
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, make_project

import sys
sys.path.insert(0, str(SCRIPTS.parent / "scripts" if False else SCRIPTS))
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


def apps_of(cfg):
    if cfg is None:
        return None
    return [(a.path, a.stack, a.database, a.migrations) for a in cfg.apps]


def read_with(fn, root):
    try:
        return ("ok", apps_of(fn(root)))
    except Exception as e:  # ConfigError from either reader
        return ("err", type(e).__name__, str(e))


class ConfigContract(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def both(self, root):
        from omi_lint.shared.adapters.settings_file import load_config as load_lint
        from omi_skills.shared.adapters.settings_file import load_config as load_skills
        a = read_with(load_skills, root)
        b = read_with(load_lint, root)
        return a, b

    def assert_same(self, root, label):
        a, b = self.both(root)
        with self.subTest(sample=label):
            if a[0] == "ok":
                self.assertEqual(b[0], "ok", f"lint refused what skills accepted: {b}")
                self.assertEqual(a[1], b[1])
            else:
                self.assertEqual(b[0], "err", f"lint accepted what skills refused: {b}")
                self.assertEqual(a[1:], b[1:], f"error text differs: {a} vs {b}")

    def test_every_stack(self):
        # Catches: one reader knowing a stack the other does not, or defaulting its migrations differently.
        apps, files = [], {}
        for i, stack in enumerate(STACK_DIRS):
            path = f"app{i}"
            extra = {"apps": []}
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
        (d1, f1) = STACK_DIRS["go"]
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
        # skills-not-object needs the whole file as the skills section being a list.
        for label, (cfg, files) in samples.items():
            with self.subTest(sample=label):
                sub = Path(self.tmp) / label.replace(" ", "_").replace("/", "_")
                root = make_project(str(sub), cfg, files)
                if label == "skills not object":
                    (root / ".omi/omi-setting.json").write_text(
                        json.dumps({"version": 1, "skills": [1]}), encoding="utf-8")
                self.assert_same(root, label)

    def test_no_config_is_none_in_both(self):
        # Catches: no config being an error in one reader and silence in the other.
        root = make_project(self.tmp, None, {"main.go": ""})
        a, b = self.both(root)
        self.assertEqual((a, b), (("ok", None), ("ok", None)))


if __name__ == "__main__":
    unittest.main()
