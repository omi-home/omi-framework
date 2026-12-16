"""Pure import scan: of a repo's Python sources, those that import a module's path, or a named symbol from it."""
import ast

from .test_usage import module_target


def _module_of(path: str) -> str | None:
    """Dotted module of a source path (packages from its nearest scripts/ parent, like test_usage.module_target)."""
    if not path.endswith(".py"):
        return None
    package, module, _ = module_target(path)
    return f"{package}.{module}" if package else module


def _hits(node: ast.Import | ast.ImportFrom, module: str, name: str | None) -> bool:
    # shortcut: only absolute imports reach here; relative ones are rebuilt before this is called.
    if isinstance(node, ast.Import):
        return name is None and any(a.name == module or a.name.startswith(module + ".") for a in node.names)
    member = module.split(".")[-1]
    parent = module.rsplit(".", 1)[0] if "." in module else ""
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

