"""branches: new refusal and error branches of a Python file, from its AST and added lines (pure)."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain.branches import Branch, new_branches


class NewBranches(unittest.TestCase):
    def test_if_ending_in_raise(self):
        # Catches: a new guard with no proof not reported, or its line taken from the raise.
        text = ("def f(x):\n"
                "    if x < 0:\n"
                "        raise ValueError(x)\n"
                "    return x\n")
        self.assertEqual(new_branches(text, [2, 3]), [Branch(2, 3, "refusal")])

    def test_elif_ending_in_return(self):
        # Catches: an added `elif` missed, or the old `if` above it named instead.
        text = ("def f(x):\n"
                "    if x > 0:\n"
                "        y = 1\n"
                "    elif x == 0:\n"
                "        return None\n"
                "    return x\n")
        self.assertEqual(new_branches(text, [4, 5]), [Branch(4, 5, "refusal")])

    def test_except_handler(self):
        # Catches: an added `except` handler with a `pass` body not reported as an error branch.
        text = ("def f():\n"
                "    try:\n"
                "        g()\n"
                "    except OSError:\n"
                "        pass\n")
        self.assertEqual(new_branches(text, [4, 5]), [Branch(4, 5, "error")])

    def test_old_if_with_a_changed_body_line(self):
        # Catches: a line added inside an existing branch naming the branch again.
        text = ("def f(x):\n"
                "    if x < 0:\n"
                "        raise ValueError(x)\n"
                "    return x\n")
        self.assertEqual(new_branches(text, [3]), [])

    def test_syntax_error(self):
        # Catches: a file ast cannot parse crashing the whole change check.
        self.assertEqual(new_branches("def f(:\n", [1]), [])

    def test_deeply_nested_expression(self):
        # Catches: a deep expression exhausting recursion before the branch below it is read.
        text = ('x = ' + ' + '.join(['"a"'] * 1100) + '\n'
                'if x:\n'
                '    raise ValueError(x)\n')
        self.assertEqual(new_branches(text, [1, 2, 3]), [Branch(2, 3, "refusal")])

    def test_parse_recursion_error(self):
        # Catches: ast.parse raising RecursionError on very deep source crashing the check.
        text = ('x = ' + '-' * 5000 + '1\n'
                'if x:\n'
                '    raise ValueError(x)\n')
        self.assertEqual(new_branches(text, [1, 2, 3]), [])


if __name__ == "__main__":
    unittest.main()
