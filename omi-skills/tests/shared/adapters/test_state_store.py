import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from omi_skills.shared.adapters.state_store import filter_new, load_baseline, write_baseline
from omi_skills.shared.domain.violation import Violation


class StateStore(unittest.TestCase):
    def test_baseline_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_baseline(root, {"b", "a", "a"})
            self.assertEqual(load_baseline(root), {"a", "b"})

    def test_filter_new_counts_baselined(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baselined = Violation("naming", "a.py", None, "bad", "fix")
            fresh = Violation("layout", "b.py", None, "bad", "fix")
            write_baseline(root, [baselined.key])
            self.assertEqual(filter_new(root, [baselined, fresh]), ([fresh], 1))


if __name__ == "__main__":
    unittest.main()
