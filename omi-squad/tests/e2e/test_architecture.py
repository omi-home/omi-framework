"""The moved code follows the Clean layout: omi-check's architecture rules find no violation on a migrated path."""
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SKILLS_SCRIPTS = PLUGIN.parent / "omi-skills" / "scripts"
if str(SKILLS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILLS_SCRIPTS))

MIGRATED: tuple[str, ...] = ("omi-squad/scripts/omi_squad/shared/", "omi-squad/tests/shared/",
                      "omi-squad/scripts/omi_squad/agents/", "omi-squad/tests/agents/",
                      "omi-squad/scripts/omi_squad/plan/", "omi-squad/tests/plan/",
                      "omi-squad/scripts/omi_squad/pipeline/", "omi-squad/tests/pipeline/",
                      "omi-squad/scripts/omi_squad/quality/", "omi-squad/tests/quality/",
                      "omi-squad/scripts/omi_squad/release/", "omi-squad/tests/release/",
                      "omi-squad/scripts/omi_squad/workspace/", "omi-squad/tests/workspace/")


class Architecture(unittest.TestCase):
    def test_moved_code_follows_the_layout(self):
        # Catches: a moved module breaking the dependency, flat-file, mirror or divider rules.
        from omi_check.architecture.adapters.file_source import FileSource
        from omi_check.architecture.adapters.js_imports import JsImports
        from omi_check.architecture.adapters.python_imports import PythonImports
        from omi_check.architecture.use_cases.check_tree import check_tree
        from omi_check.config import App, Config

        cfg = Config(root=PLUGIN.parent, apps=[App(path="omi-squad", stack="plugin")], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        bad = [v for v in violations if v.path.startswith(MIGRATED)]
        self.assertEqual(bad, [], "\n".join(v.format() for v in bad))


if __name__ == "__main__":
    unittest.main()
