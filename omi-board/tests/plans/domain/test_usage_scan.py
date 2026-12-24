"""plans.domain.usage_scan: does a test file use a modified module."""
import unittest

from helpers import CHECK_MODULE as ITEMS
from omi_board.plans.domain.usage_scan import uses


class Uses(unittest.TestCase):
    def test_python_from_package_import(self):
        t = "omi-board/tests/test_a.py"
        self.assertTrue(uses(t, "from omi_board import items, quota\n", "omi-board/scripts/omi_board/quota.py"))
        self.assertFalse(uses(t, "from omi_board import itemsx\n", ITEMS))

    def test_python_parenthesised_and_dotted(self):
        t = "omi-board/tests/test_a.py"
        self.assertTrue(uses(t, "from omi_board import (\n    store,\n    items,\n)\n", ITEMS))
        self.assertTrue(uses(t, "from omi_board.items import effective_level\n", ITEMS))

    def test_js_import(self):
        self.assertTrue(uses("omi-board/tests/web/a.mjs",
                             'import { a } from "../../scripts/omi_board/web/settings.js";',
                             "omi-board/scripts/omi_board/web/settings.js"))

    def test_entry_script_same_plugin_only(self):
        text, script = 'SCRIPT = "omi_board.py"', "omi-board/scripts/omi_board.py"
        self.assertTrue(uses("omi-board/tests/helpers.py", text, script))
        self.assertFalse(uses("omi-squad/tests/helpers.py", text, script))

    def test_root_scripts_entry_matches_any_test(self):
        self.assertTrue(uses("tests/test_run.py", 'RUN = "run.py"', "scripts/run.py"))

    def test_src_layout(self):
        t = "tests/test_models.py"
        self.assertTrue(uses(t, "from app import models\n", "src/app/models.py"))
        self.assertTrue(uses(t, "from app.models import X\n", "app/models.py"))
        self.assertTrue(uses(t, "import app.sub.x\n", "app/sub/x.py"))

    def test_noncode_parent_file_in_one_quoted_path(self):
        skill = "omi-skills/skills/plan/SKILL.md"
        t = "omi-skills/tests/test_skills.py"
        self.assertTrue(uses(t, '(SKILLS / "plan/SKILL.md")\n', skill))

    def test_noncode_parent_and_file_as_joined_quoted_parts(self):
        skill = "omi-skills/skills/plan/SKILL.md"
        t = "omi-skills/tests/test_skills.py"
        self.assertTrue(uses(t, 'folder / "plan" / "SKILL.md"\n', skill))
        self.assertTrue(uses(t, 'ROOT / "skills/plan" / "SKILL.md"\n', skill))
        self.assertFalse(uses(t, 'folder / "tdd" / "SKILL.md"\n', skill))
        self.assertFalse(uses(t, '"tdd" / "SKILL.md"\n', skill))

    def test_noncode_name_joined_to_quoted_file(self):
        skill = "omi-skills/skills/plan/SKILL.md"
        t = "omi-skills/tests/test_skills.py"
        self.assertTrue(uses(t, '(d / "SKILL.md").read_text()\n', skill))
        self.assertTrue(uses(t, 'Path(d) / "SKILL.md"\n', skill))
        self.assertTrue(uses(t, 'Path(__file__).parents[2] / "SKILL.md"\n', skill))

    def test_noncode_needs_whole_parent_segment_and_a_path(self):
        skill = "omi-skills/skills/plan/SKILL.md"
        t = "omi-skills/tests/test_skills.py"
        self.assertFalse(uses(t, '"myplan/SKILL.md"\n', skill))
        self.assertFalse(uses(t, "SKILL.md missing\n", skill))

    def test_noncode_other_plugin_test_never_uses(self):
        skill = "omi-skills/skills/plan/SKILL.md"
        t = "omi-board/tests/test_board.py"
        self.assertFalse(uses(t, '(SKILLS / "plan/SKILL.md")\n', skill))
        self.assertFalse(uses(t, '(d / "SKILL.md").read_text()\n', skill))

    def test_noncode_repo_root_tests_use_a_root_file(self):
        self.assertTrue(uses("tests/test_docs.py", '"docs/api.md"\n', "docs/api.md"))
        self.assertFalse(uses("other/tests/test_docs.py", '"docs/api.md"\n', "docs/api.md"))

    def test_noncode_file_without_parent_only_matches_a_joined_name(self):
        t = "tests/test_readme.py"
        self.assertTrue(uses(t, '(d / "README.md").read_text()\n', "README.md"))
        self.assertFalse(uses(t, '"docs/README.md"\n', "README.md"))
        self.assertFalse(uses(t, 'f"{d}/README.md"\n', "README.md"))
        self.assertFalse(uses(t, "README.md missing\n", "README.md"))


if __name__ == "__main__":
    unittest.main()
