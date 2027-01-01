"""New refusal and error branches of a Python file, from its AST and added lines (pure)."""
import ast
from dataclasses import dataclass


@dataclass(frozen=True)
class Branch:
    first: int
    last: int
    kind: str


def new_branches(text: str, added: list[int]) -> list[Branch]:
    """The `if`/`elif` refusals and `except` handlers whose first line is in `added`, in line order."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    lines = set(added)
    found: list[Branch] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and isinstance(node.body[-1], (ast.Raise, ast.Return)):
            found.append(Branch(node.lineno, node.body[-1].end_lineno, "refusal"))
        elif isinstance(node, ast.ExceptHandler):
            found.append(Branch(node.lineno, node.body[-1].end_lineno, "error"))
    return sorted((b for b in found if b.first in lines), key=lambda b: b.first)
