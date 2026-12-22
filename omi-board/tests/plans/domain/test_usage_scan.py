"""plans.domain.test_usage: does a test file use a modified module."""
import unittest

from helpers import CHECK_MODULE as ITEMS
from omi_board.plans.domain.test_usage import uses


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


if __name__ == "__main__":
    unittest.main()
