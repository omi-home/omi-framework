"""lint_result: which violations refuse a change, and the text the engineer gets."""
import unittest

from fake_ports import lint_payload, violation
from omi_squad.pipeline.domain.lint_result import blocking, gate_text


class LintResult(unittest.TestCase):
    def test_new_violations_block_only_in_mode_block(self):
        # Catches: a project in mode `warn` refused for its tree, or the change's own rules let through there.
        change, new = violation("lost-tests", "t.py"), violation("layout", "a.go")
        self.assertEqual(blocking(lint_payload(change, new=[new])), [change, new])
        self.assertEqual(blocking(lint_payload(change, new=[new], mode="warn")), [change])

    def test_gate_text_with_and_without_a_line(self):
        self.assertEqual(
            gate_text([violation("hidden-test", "t/test_a.py", "pytest cannot collect test_b", line=12, fix="move it"),
                       violation("lost-tests", "a_test.go", "loses 5 test definitions (-5 +0)", fix="restore them")]),
            "The gate refused the change:\n"
            "- t/test_a.py:12: [hidden-test] pytest cannot collect test_b → move it\n"
            "- a_test.go: [lost-tests] loses 5 test definitions (-5 +0) → restore them\n"
            "Fix them and commit.")


if __name__ == "__main__":
    unittest.main()
