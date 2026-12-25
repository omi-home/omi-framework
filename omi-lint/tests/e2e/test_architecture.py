"""The whole omi-lint plugin follows the Clean layout."""
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


class Architecture(unittest.TestCase):
    def test_moved_code_follows_the_layout(self):
        from omi_lint.architecture.adapters.js_imports import JsImports
        from omi_lint.architecture.adapters.python_imports import PythonImports
        from omi_lint.architecture.use_cases.check_tree import check_tree
        from omi_lint.shared.adapters.file_source import FileSource
        from omi_lint.shared.domain.config import App, Config

        cfg = Config(root=PLUGIN.parent, apps=[App(path="omi-lint", stack="plugin")], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        self.assertEqual(violations, [], "\n".join(v.format() for v in violations))


if __name__ == "__main__":
    unittest.main()
