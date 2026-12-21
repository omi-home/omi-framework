import unittest

import helpers  # noqa: F401
from omi_skills.shared.domain.violation import Violation


class ViolationTests(unittest.TestCase):
    def test_key_is_stable(self):
        self.assertEqual(Violation("naming", "api/A.go", 3, "bad", "rename to a.go").key,
                         "naming|api/A.go|bad")

    def test_format_shows_path_line_and_fix(self):
        self.assertEqual(Violation("naming", "api/A.go", 3, "bad", "rename to a.go").format(),
                         "api/A.go:3: [naming] bad → rename to a.go")


if __name__ == "__main__":
    unittest.main()
