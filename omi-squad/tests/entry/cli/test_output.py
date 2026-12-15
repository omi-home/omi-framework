"""CLI output: stop lines, and the exit code a set of stops or one outcome maps to."""
import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from omi_squad.entry.cli import output
from omi_squad.pipeline.domain.stops import Stop


class Output(unittest.TestCase):
    def test_stop_line(self):
        self.assertEqual(output._stop_line(Stop("OMI-1", "merged", "abc")), "OMI-1 merged: abc")
        self.assertEqual(output._stop_line(Stop("OMI-1", "blocked", "")), "OMI-1 blocked")

    def test_stops_exit_codes(self):
        # Catches: an infrastructure stop not winning over a stop that needs main, or merged needing main.
        merged, blocked, infra = Stop("A", "merged", "x"), Stop("B", "blocked", "y"), Stop("C", "infra", "z")
        self.assertEqual(output._stops_out([merged])[2], 0)
        self.assertEqual(output._stops_out([merged, blocked])[2], 10)
        self.assertEqual(output._stops_out([blocked, infra])[2], 3)
        self.assertEqual(output._stops_out([])[1:], ("(nothing to run)", 0))

    def test_stops_skip_streamed_lines(self):
        a, b = Stop("A", "merged", "x"), Stop("B", "blocked", "")
        data, text, _ = output._stops_out([a, b], streamed=[a])
        self.assertEqual(text, "B blocked")
        self.assertEqual([d["key"] for d in data], ["A", "B"])

    def test_outcome_exit_codes(self):
        self.assertEqual(output._outcome_out("A", "ok", "")[1:], ("A ok", 0))
        self.assertEqual(output._outcome_out("A", "infra", "down")[1:], ("A infra: down", 3))
        self.assertEqual(output._outcome_out("A", "blocked", "")[2], output.EXIT_NEEDS_MAIN)


if __name__ == "__main__":
    unittest.main()
