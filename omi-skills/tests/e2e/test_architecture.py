"""The moved shared and layout code follows the Clean layout."""
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

MIGRATED: tuple[str, ...] = (
    "omi-skills/scripts/omi_skills/",
    "omi-skills/scripts/omi-check.py",
    "omi-skills/scripts/omi_setup.py",
    "omi-skills/scripts/omi_db_docs.py",
    "omi-skills/scripts/omi_db_entry.py",
    "omi-skills/scripts/omi_db_plan_check.py",
    "omi-skills/scripts/omi_debt.py",
    "omi-skills/tests/shared/",
    "omi-skills/tests/layout/",
    "omi-skills/tests/database/",
    "omi-skills/tests/entry/",
    "omi-skills/tests/architecture/",
    "omi-skills/tests/setup/",
    "omi-skills/tests/debt/",
)


class Architecture(unittest.TestCase):
    def test_moved_code_follows_the_layout(self):
        from omi_skills.architecture.adapters.js_imports import JsImports
        from omi_skills.architecture.adapters.python_imports import PythonImports
        from omi_skills.architecture.use_cases.check_tree import check_tree
        from omi_skills.shared.adapters.file_source import FileSource
        from omi_skills.shared.domain.config import App, Config

        cfg = Config(root=PLUGIN.parent, apps=[App(path="omi-skills", stack="plugin")], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        bad = [v for v in violations if v.path.startswith(MIGRATED)]
        self.assertEqual(bad, [], "\n".join(v.format() for v in bad))


if __name__ == "__main__":
    unittest.main()
