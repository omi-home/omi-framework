"""The moved code follows the Clean layout: omi-check's architecture rules find no violation on a migrated path."""
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SKILLS_SCRIPTS = PLUGIN.parent / "omi-skills" / "scripts"
if str(SKILLS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILLS_SCRIPTS))

MIGRATED: tuple[str, ...] = ("omi-board/scripts/omi_board/shared/", "omi-board/tests/shared/", "omi-board/scripts/omi_board/items/", "omi-board/tests/items/", "omi-board/scripts/omi_board/entry/wiring.py", "omi-board/scripts/omi_board/milestones/", "omi-board/tests/milestones/", "omi-board/scripts/omi_board/coordination/", "omi-board/tests/coordination/", "omi-board/scripts/omi_board/findings/", "omi-board/tests/findings/", "omi-board/scripts/omi_board/runs/", "omi-board/tests/runs/", "omi-board/tests/e2e/runs/", "omi-board/scripts/omi_board/documents/", "omi-board/tests/documents/", "omi-board/tests/e2e/documents/", "omi-board/scripts/omi_board/plans/", "omi-board/tests/plans/", "omi-board/tests/e2e/plans/", "omi-board/scripts/omi_board/quota/", "omi-board/tests/quota/", "omi-board/tests/e2e/quota/", "omi-board/scripts/omi_board/accounts/", "omi-board/tests/accounts/", "omi-board/tests/e2e/accounts/", "omi-board/scripts/omi_board/profiles/", "omi-board/tests/profiles/", "omi-board/tests/e2e/profiles/", "omi-board/scripts/omi_board/settings/", "omi-board/tests/settings/", "omi-board/tests/e2e/settings/", "omi-board/scripts/omi_board/views/", "omi-board/tests/views/", "omi-board/scripts/omi_board/entry/", "omi-board/tests/entry/", "omi-board/tests/e2e/web/", "omi-board/scripts/omi_board/web/main.js", "omi-board/scripts/omi_board/web/shared/", "omi-board/scripts/omi_board/web/markdown/", "omi-board/scripts/omi_board/web/filters/", "omi-board/scripts/omi_board/web/board/", "omi-board/tests/web/")


class Architecture(unittest.TestCase):
    def test_moved_code_follows_the_layout(self):
        from omi_check.architecture.adapters.file_source import FileSource
        from omi_check.architecture.adapters.js_imports import JsImports
        from omi_check.architecture.adapters.python_imports import PythonImports
        from omi_check.architecture.use_cases.check_tree import check_tree
        from omi_check.config import App, Config

        cfg = Config(root=PLUGIN.parent, apps=[App(path="omi-board", stack="plugin")], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        bad = [v for v in violations if v.path.startswith(MIGRATED)]
        self.assertEqual(bad, [], "\n".join(v.format() for v in bad))


if __name__ == "__main__":
    unittest.main()
