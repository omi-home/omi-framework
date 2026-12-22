"""omi_board.shared.domain.ordering: a name placed in an ordered list."""
import unittest

from omi_board.shared.domain.ordering import place


class Ordering(unittest.TestCase):
    def test_place_clamps_and_shifts(self):
        names, position = place(["a", "b", "c"], "c", 1)
        self.assertEqual((names, position), (["c", "a", "b"], 1))
        names, position = place(["a", "b"], "b", 9)
        self.assertEqual((names, position), (["a", "b"], 2))


if __name__ == "__main__":
    unittest.main()
