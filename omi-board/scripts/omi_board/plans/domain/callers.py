"""Pure call scan (Python `ast`): the functions a file defines, and whether a source calls one of them."""
import ast

from . import importers as _importers


def definitions(text: str) -> set[str]:
    """Names of functions/async functions a file defines at module level or as methods (nested defs excluded)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    out = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.add(node.name)
        elif isinstance(node, ast.ClassDef):
            out.update(child.name for child in node.body
                       if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return out


def calls(text: str, name: str) -> bool:
    """Whether a source calls `name(...)` — bare, as `obj.name(...)` or `self.name(...)`."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == name:
                return True
            if isinstance(func, ast.Attribute) and func.attr == name:
                return True
    return False


def callers(module_path: str, sources: dict[str, str], name: str) -> list[str]:
    """Sorted production source paths (excluding the defining file) that import from `module_path` and call `name`:
    `from ..mod import name; name()` or `import ..mod` then `mod.name()`/`obj.name()`."""
    found = set(_importers.importers(module_path, sources, name=name))
    found.update(_importers.importers(module_path, sources))
    return sorted(src for src in found if calls(sources[src], name))
