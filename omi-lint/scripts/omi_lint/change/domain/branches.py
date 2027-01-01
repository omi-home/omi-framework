"""New refusal and error branches of a Python file, from its AST and added lines (pure)."""
import ast
from dataclasses import dataclass


@dataclass(frozen=True)
class Branch:
    first: int
    last: int
    kind: str


def _branches(node: ast.AST, found: list[Branch]) -> None:
    if isinstance(node, ast.If):
        if node.body and isinstance(node.body[-1], (ast.Raise, ast.Return)):
            found.append(Branch(node.lineno, node.body[-1].end_lineno, "refusal"))
    elif isinstance(node, ast.ExceptHandler):
        if node.body:
            found.append(Branch(node.lineno, node.body[-1].end_lineno, "error"))
    for child in ast.iter_child_nodes(node):
        _branches(child, found)


def new_branches(text: str, added: list[int]) -> list[Branch]:
    """The `if`/`elif` refusals and `except` handlers whose first line is in `added`, in line order."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    lines = set(added)
    found: list[Branch] = []
    _branches(tree, found)
    return sorted((b for b in found if b.first in lines), key=lambda b: b.first)
