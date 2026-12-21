"""FileSource: the real adapter over `walk.iter_files` and the filesystem."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_project

from omi_skills.shared.adapters.file_source import FileSource
from omi_skills.shared.ports import FileSource as FileSourcePort
from omi_skills.shared.adapters.settings_file import load_config
from omi_skills.shared.domain.config import App, Config


def cfg_for(root, app_path="plug"):
    return Config(root=Path(root), apps=[App(app_path, "plugin")])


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
            cfg = cfg_for(root)
            cfg.ignore = ["plug/skip/**"]
            src = FileSource()
            self.assertEqual(src.files(cfg, cfg.apps[0], (".py", ".js", ".mjs")),
                             ["plug/a.py", "plug/b.js", "plug/c.mjs"])

    def test_read_and_exists(self):
        # Catches: read/exists missing a file that is there, or inventing one that is not.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"apps": [{"path": "plug", "stack": "plugin"}]},
                                {"plug/a.py": "x = 1\n"})
            src = FileSource()
            cfg = cfg_for(root)
            self.assertEqual(src.read(root / "plug/a.py"), "x = 1\n")
            self.assertTrue(src.exists(root / "plug/a.py"))
            self.assertFalse(src.exists(root / "plug/missing.py"))
            with self.assertRaises(OSError):
                src.read(root / "plug/missing.py")
            self.assertEqual(cfg.apps[0].stack, "plugin")


if __name__ == "__main__":
    unittest.main()
