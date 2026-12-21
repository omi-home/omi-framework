"""The moved code follows the Clean layout: omi-check's architecture rules find no violation on a migrated path."""
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SKILLS_SCRIPTS = PLUGIN.parent / "omi-skills" / "scripts"
if str(SKILLS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILLS_SCRIPTS))

MIGRATED: tuple[str, ...] = ("omi-board/",)


class Architecture(unittest.TestCase):
    def test_moved_code_follows_the_layout(self):
        from omi_skills.shared.adapters.file_source import FileSource
        from omi_skills.architecture.adapters.js_imports import JsImports
        from omi_skills.architecture.adapters.python_imports import PythonImports
        from omi_skills.architecture.use_cases.check_tree import check_tree
        from omi_skills.shared.domain.config import App, Config

        cfg = Config(root=PLUGIN.parent, apps=[App(path="omi-board", stack="plugin")], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        # test_skill.py tests the board skill document (spec rule 4), not a module:
        # its name follows the document, so the mirror rule has no source for it.
        bad = [v for v in violations if v.path.startswith(MIGRATED) and v.path != "omi-board/tests/test_skill.py"]
        self.assertEqual(bad, [], "\n".join(v.format() for v in bad))


if __name__ == "__main__":
    unittest.main()
