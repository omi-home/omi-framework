"""LocalShell: a command in a folder of the workspace, its output on stderr."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS

CHILD = """import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from omi_lint.change.adapters.shell import LocalShell
code = LocalShell(Path(sys.argv[2])).run(sys.argv[3], "api")
print(f"code {code}", file=sys.stderr)
"""


class Shell(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "api").mkdir()
        (self.root / "api/probe.py").write_text(
            "import os, sys\nprint('out', os.path.basename(os.getcwd()))\n"
            "print('err', file=sys.stderr)\nprint('read', repr(sys.stdin.read()))\nsys.exit(3)\n", encoding="utf-8")

    def test_exit_code_folder_and_nothing_on_stdout(self):
        done = subprocess.run([sys.executable, "-c", CHILD, str(SCRIPTS), str(self.root),
                               f'"{sys.executable}" probe.py'],
                              capture_output=True, text=True, input="typed", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertIn("out api", done.stderr)
        self.assertIn("err", done.stderr)
        self.assertIn("code 3", done.stderr)
        self.assertIn("read ''", done.stderr)  # a linter that asks for input never hangs the gate


if __name__ == "__main__":
    unittest.main()
