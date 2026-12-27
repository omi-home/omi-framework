"""StderrWarnings: the line a user sees, on stderr only."""
import contextlib
import io
import unittest

import helpers  # noqa: F401
from omi_squad.shared.adapters.stderr_warnings import StderrWarnings


class Warn(unittest.TestCase):
    def test_line_goes_to_stderr_with_the_prefix(self):
        # Catches: a changed line, or one on stdout, which carries `--json`.
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            StderrWarnings().warn("OMI-2: something")
        self.assertEqual((out.getvalue(), err.getvalue()), ("", "omi-squad: OMI-2: something\n"))


if __name__ == "__main__":
    unittest.main()
