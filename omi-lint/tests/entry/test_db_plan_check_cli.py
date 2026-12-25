import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from helpers import SCRIPTS  # noqa: F401

import omi_db_plan_check  # noqa: E402


def run(argv):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = omi_db_plan_check.main(argv)
    return code, out.getvalue()


class DbPlanCheckCli(unittest.TestCase):
    def test_plan_check_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.sql"
            path.write_text("ALTER TABLE orders ADD COLUMN note text;\n", encoding="utf-8")
            self.assertEqual(run([str(path)])[0], 0)
            path.write_text("ALTER TABLE orders DROP COLUMN note;\n", encoding="utf-8")
            code, out = run([str(path)])
            self.assertEqual(code, 1)
            self.assertIn(":1: DROP COLUMN", out)


if __name__ == "__main__":
    unittest.main()
