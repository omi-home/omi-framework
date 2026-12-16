"""Pure import scan: of a repo's Python sources, those that import a module's path, or a named symbol from it."""
import ast
import re
from pathlib import PurePosixPath

from .test_usage import _target


def _module_of(path: str) -> str | None:
    """Dotted module of a source path (packages from its nearest scripts/ parent, like test_usage._target)."""
    if not path.endswith(".py"):
        return None
    package, module, _ = _target(path)
    return f"{package}.{module}" if package else module


def _hits(node: ast.Import | ast.ImportFrom, module: str, name: str | None) -> bool:
    if isinstance(node, ast.Import):
        return name is None and any(a.name == module or a.name.startswith(module + ".") for a in node.names)
    member = module.split(".")[-1]
    parent = module.rsplit(".", 1)[0] if "." in module else ""
    if node.module is None:  # `from pkg import mod` (absolute form of a relative import has a module)
        names = [a.name for a in node.names]
        return member in names if name is None else \
            name in names and parent == ""
    if node.module == module or (name is None and node.module.startswith(module + ".")):
        return name is None or any(a.name == name for a in node.names)
    if name is None:  # `from pkg import mod`
        return node.module == parent and parent != "" and member in [a.name for a in node.names]
    return False


def importers(module_path: str, sources: dict[str, str], name: str | None = None) -> list[str]:
    """Sorted source paths (excluding the module itself) whose imports reach `module_path`; with `name`,
    those importing that symbol from it. Relative `from .mod import x` in the same package reaches it."""
    module = _module_of(module_path)
    if module is None:
        return []
    out = []
    for path, text in sources.items():
        if path == module_path or not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        package = path.rsplit("/", 1)[0] if "/" in path else ""
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                # Rebuild the absolute module the relative import names, by package of the importing file.
                parts = package.split("/") if package else []
                if node.level > 1:
                    parts = parts[:-node.level + 1]
                _m = _module_of(f"{'/'.join(parts)}/__placeholder__.py") if parts else ""
                abs_pkg = _m.rsplit(".", 1)[0] if "." in _m else ""
                mod = node.module or ""
                full = f"{abs_pkg}.{mod}" if abs_pkg and mod else (abs_pkg or mod)
                if name is None:
                    hit = full == module or full.startswith(module + ".") or \
                        (full == module.rsplit(".", 1)[0] and module.split(".")[-1] in
                         [a.name for a in node.names])
                else:
                    hit = full == module and name in [a.name for a in node.names]
                if hit:
                    out.append(path)
                    break
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)) and _hits(node, module, name):
                out.append(path)
                break
    return sorted(out)


_DELETE_WORDS = ("delete", "deletes", "deleted", "remove", "removes", "removed")
_MOVE_WORDS = ("move", "moves", "moved", "moving")


def deleted_modules(task: dict) -> list[str]:
    """Modify paths the task deletes: its note (the rest of the Files bullet) says so. The plan parser keeps
    only the path, so the note is recovered from the body the parser stores for the task."""
    out = []
    body = task.get("body") or ""
    for raw in body.splitlines():
        stripped = raw.strip()
        if not stripped.startswith("-") or "Modify:" not in stripped:
            continue
        spans = re.findall(r"`([^`]+)`", stripped)
        for span in spans:
            path = span.strip()
            if not path.endswith(".py"):
                continue
            if path in {a for _, a in task.get("files", [])} and \
                    any(re.search(rf"\b{w}\b", stripped.lower()) for w in _DELETE_WORDS) and path not in out:
                out.append(path)
    return out


def moved_names(task: dict, module: str) -> list[str]:
    """Names the task says move out of `module`: backticked names on its Modify bullet next to a move word."""
    out = []
    for raw in (task.get("body") or "").splitlines():
        stripped = raw.strip()
        if "Modify:" not in stripped or f"`{module}`" not in stripped:
            continue
        if not any(re.search(rf"\b{w}\b", stripped.lower()) for w in _MOVE_WORDS):
            continue
        for span in re.findall(r"`([^`]+)`", stripped):
            name = span.strip().split("(")[0]
            if name != module and re.fullmatch(r"[A-Za-z_]\w*", name or "") and name not in out:
                out.append(name)
    return out
