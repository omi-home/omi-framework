"""Section dividers: comment lines that mark several responsibilities in one file."""
import re

_DIVIDER = re.compile(r"^\s*(#|//)\s*([-=*])\2{2,}.*\w|^\s*#region\b")


def lines(text: str) -> list[int]:
    """1-based line numbers of divider comments in `text`."""
    return [n for n, line in enumerate(text.splitlines(), 1) if _DIVIDER.match(line)]
