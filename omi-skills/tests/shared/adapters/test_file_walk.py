import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from omi_skills.shared.adapters.file_walk import is_ignored, iter_files
from omi_skills.shared.domain.config import App, Config


class FileWalk(unittest.TestCase):
    def test_ignored_dirs_are_pruned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "node_modules").mkdir()
            (root / "node_modules/x.go").write_text("", encoding="utf-8")
            (root / "internal").mkdir()
            (root / "internal/x.go").write_text("", encoding="utf-8")
            cfg = Config(root=root, apps=[App(path=".", stack="go")])
            self.assertEqual(list(iter_files(cfg, cfg.apps[0], (".go",))), ["internal/x.go"])

    def test_ignore_globs(self):
        self.assertTrue(is_ignored("a/b.py", ["a/**"]))


if __name__ == "__main__":
    unittest.main()
