"""The whole omi-skills plugin follows the Clean layout."""
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

MIGRATED: tuple[str, ...] = ("omi-skills/",)


class Architecture(unittest.TestCase):
    def test_moved_code_follows_the_layout(self):
        from omi_skills.architecture.adapters.js_imports import JsImports
        from omi_skills.architecture.adapters.python_imports import PythonImports
        from omi_skills.architecture.use_cases.check_tree import check_tree
        from omi_skills.shared.adapters.file_source import FileSource
        from omi_skills.shared.domain.config import App, Config

        cfg = Config(root=PLUGIN.parent, apps=[App(path="omi-skills", stack="plugin")],
                     ignore=["omi-skills/skills/ui-design/scripts/**"], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        bad = [v for v in violations if v.path.startswith(MIGRATED)]
        self.assertEqual(bad, [], "\n".join(v.format() for v in bad))

    def test_repo_as_one_app_follows_the_layout(self):
        # Catches (OMI-428): the same import passing per plugin but failing when the
        # workspace's own config covers the repo as one app.
        from omi_skills.architecture.adapters.js_imports import JsImports
        from omi_skills.architecture.adapters.python_imports import PythonImports
        from omi_skills.architecture.use_cases.check_tree import check_tree
        from omi_skills.shared.adapters.file_source import FileSource
        from omi_skills.shared.domain.config import App, Config

        repo = PLUGIN.parent
        cfg = Config(root=repo.parent, apps=[App(path=repo.name, stack="plugin")],
                     ignore=[f"{repo.name}/omi-skills/skills/ui-design/scripts/**"], architecture=True)
        violations = check_tree(cfg, FileSource(), PythonImports(), JsImports())
        self.assertEqual(violations, [], "\n".join(v.format() for v in violations))


if __name__ == "__main__":
    unittest.main()
