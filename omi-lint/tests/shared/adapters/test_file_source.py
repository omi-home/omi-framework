"""FileSource: the real adapter over `walk.iter_files` and the filesystem."""
import tempfile
import unittest
from types import SimpleNamespace

from helpers import make_project

from omi_lint.shared.adapters.file_source import FileSource
from omi_lint.shared.ports import FileSource as FileSourcePort
from omi_lint.shared.adapters.settings_file import load_config


class FileSourceTests(unittest.TestCase):
    def test_is_a_file_source_port(self):
        # Catches: the adapter not satisfying the port the use cases depend on.
        self.assertIsInstance(FileSource(), FileSourcePort)

    def test_files_walks_with_extensions_and_cfg_ignore(self):
        # Catches: files() returning paths the walk would prune (ignored dirs/globs, other exts).
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"apps": [{"path": "plug", "stack": "plugin"}], "ignore": ["plug/skip/**"]}, {
                "plug/a.py": "x = 1\n",
                "plug/b.js": "export {}\n",
                "plug/c.mjs": "export {}\n",
                "plug/d.txt": "text\n",
                "plug/node_modules/pkg/e.py": "import os\n",
                "plug/skip/f.py": "import os\n",
            })
            cfg = load_config(root)
            cfg.ignore = ["plug/skip/**"]
            src = FileSource()
            self.assertEqual(src.files(cfg, cfg.apps[0], (".py", ".js", ".mjs")),
                             ["a.py", "b.js", "c.mjs"])

    def test_read_and_exists(self):
        # Catches: read/exists missing a file that is there, or inventing one that is not.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"apps": [{"path": "plug", "stack": "plugin"}]},
                                {"plug/a.py": "x = 1\n"})
            src = FileSource()
            cfg = load_config(root)
            self.assertEqual(src.read(root / "plug/a.py"), "x = 1\n")
            self.assertTrue(src.exists(root / "plug/a.py"))
            self.assertFalse(src.exists(root / "plug/missing.py"))
            with self.assertRaises(OSError):
                src.read(root / "plug/missing.py")
            self.assertEqual(cfg.apps[0].stack, "plugin")

    def test_ignored_matches_the_path_glob(self):
        # Catches: a created path under an ignore glob still checked.
        cfg = SimpleNamespace(ignore=["web/legacy/**"])
        self.assertTrue(FileSource().ignored(cfg, "web/legacy/x/A.tsx"))

    def test_ignored_matches_an_ignored_parent_folder(self):
        # Catches: the walk prunes at an ignored folder, so its children are never seen.
        cfg = SimpleNamespace(ignore=["web/legacy"])
        self.assertTrue(FileSource().ignored(cfg, "web/legacy/x/A.tsx"))

    def test_ignored_does_not_match_a_sibling_path(self):
        # Catches: an ignore glob for one folder ignoring everything else too.
        cfg = SimpleNamespace(ignore=["web/legacy/**"])
        self.assertFalse(FileSource().ignored(cfg, "web/src/A.tsx"))

    def test_ignored_with_no_globs_is_false(self):
        # Catches: every created path refused when no ignores are configured.
        cfg = SimpleNamespace(ignore=[])
        self.assertFalse(FileSource().ignored(cfg, "web/legacy/x/A.tsx"))

    def test_ignored_matches_an_ignored_dir_folder(self):
        # Catches: a path under build/ still checked, although the walk prunes there.
        cfg = SimpleNamespace(ignore=[])
        self.assertTrue(FileSource().ignored(cfg, "api/build/gen.go"))

    def test_ignored_matches_a_nested_ignored_dir_folder(self):
        # Catches: a path under vendor/ still checked, although the walk prunes there.
        cfg = SimpleNamespace(ignore=[])
        self.assertTrue(FileSource().ignored(cfg, "api/vendor/x/y.go"))

    def test_ignored_does_not_match_a_file_named_like_an_ignored_dir(self):
        # Catches: a file's own name being treated as an ignored folder by the walk.
        cfg = SimpleNamespace(ignore=[])
        self.assertFalse(FileSource().ignored(cfg, "api/internal/build.go"))

    def test_ignored_does_not_match_a_normal_package_folder(self):
        # Catches: an ordinary internal package being pruned.
        cfg = SimpleNamespace(ignore=[])
        self.assertFalse(FileSource().ignored(cfg, "api/internal/a/domain/x.go"))


if __name__ == "__main__":
    unittest.main()
