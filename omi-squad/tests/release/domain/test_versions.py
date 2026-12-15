"""next_version: the next semver from Conventional Commit subjects and bodies."""
import unittest

from omi_squad.release.domain.versions import next_version


class Versions(unittest.TestCase):
    def test_next_version(self):
        cases = [
            (None, ["fix: a"], [""], "v0.0.1"),
            ("v1.2.3", ["feat: a", "fix: b"], ["", ""], "v1.3.0"),
            ("v1.2.3", ["fix(api): a"], [""], "v1.2.4"),
            ("v1.2.3", ["feat!: a"], [""], "v2.0.0"),
            ("v1.2.3", ["fix: a"], ["BREAKING CHANGE: x"], "v2.0.0"),
            ("v1.2.3", ["chore: a"], [""], "v1.2.4"),
        ]
        for last, subjects, bodies, expected in cases:
            with self.subTest(subjects=subjects, bodies=bodies):
                self.assertEqual(next_version(last, subjects, bodies), expected)



if __name__ == "__main__":
    unittest.main()
