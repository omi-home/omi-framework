"""PythonImports: imports of one Python text via ast."""
import ast

from ..domain.dependency import PATH_IO_METHODS, IoCall


class PythonImports:
    def imports(self, text: str, module: str) -> list[tuple[int, str]]:
        """(line, absolute dotted module) per import; [] on a syntax error."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return []
        found: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.append((node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom):
                base = self._base(node, module)
                # `from X import a, b` names X and X.a/X.b (F3 ruling), so a layer
                # rule sees `from pkg.feature import adapters` like `import pkg.feature.adapters`.
                # `from . import ports` names only the member (no module part).
                if node.level == 0 or node.module:
                    # `pathlib` alone is I/O, but `from pathlib import Pure*` is not.
                    if base != "pathlib" or any(a.name == "*" for a in node.names):
                        found.append((node.lineno, base))
                for alias in node.names:
                    if alias.name != "*":
                        found.append((node.lineno, f"{base}.{alias.name}" if base else alias.name))
        return found

    def protocol_methods(self, text: str) -> list[tuple[int, str, str]]:
        """(line, class, method) per method of a class inheriting Protocol (or typing.Protocol)."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return []
        found: list[tuple[int, str, str]] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef) or not self._is_protocol(node):
                continue
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found.append((item.lineno, node.name, item.name))
        return sorted(found)

    @staticmethod
    def _is_protocol(node: ast.ClassDef) -> bool:
        for base in node.bases:
            if isinstance(base, ast.Subscript):
                base = base.value
            if isinstance(base, ast.Name) and base.id == "Protocol":
                return True
            if isinstance(base, ast.Attribute) and base.attr == "Protocol" \
                    and isinstance(base.value, ast.Name) and base.value.id == "typing":
                return True
        return False

    def definitions(self, text: str) -> list[tuple[int, str]]:
        """(line, name) per top-level def, async def and class; [] on a syntax error."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return []
        return [(n.lineno, n.name) for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]

    def attribute_names(self, text: str) -> set[str]:
        """Attribute names of `x.<name>` accesses in one source text."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return set()
        return {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}

    @staticmethod
    def _base(node: ast.ImportFrom, module: str) -> str:
        """Absolute module of a from-import, resolving leading dots against `module`."""
        if node.level == 0:
            return node.module or ""
        parts = module.split(".") if module else []
        # One dot = the file's own package; each extra dot climbs one package.
        keep = max(len(parts) - node.level, 0)
        base = parts[:keep]
        if node.module:
            base += node.module.split(".")
        return ".".join(base)

    def io_calls(self, text: str) -> list[IoCall]:
        """Calls of the builtin `open` and of path I/O methods; [] on a syntax error."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return []
        ports = {(a.asname or a.name) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                 and (n.module or "").split(".")[-1] == "ports" for a in n.names}
        ports |= {(a.asname or a.name) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                  for a in n.names if a.name == "ports"}
        open_shadowed = self._defines_open(tree)
        found: list[IoCall] = []

        def visit(node, port_params: frozenset) -> None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = node.args
                typed = [x for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x]
                port_params = port_params | {x.arg for x in typed if self._is_port(x.annotation, ports)}
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Name) and f.id == "open" and not open_shadowed:
                    found.append(IoCall(node.lineno, "open", False))
                elif isinstance(f, ast.Attribute) and f.attr in PATH_IO_METHODS:
                    found.append(IoCall(node.lineno, f.attr, self._root(f.value) in port_params))
            for child in ast.iter_child_nodes(node):
                visit(child, port_params)

        visit(tree, frozenset())
        return sorted(found, key=lambda c: c.line)

    @staticmethod
    def _is_port(annotation, ports: set) -> bool:
        """The annotation is a name imported from a `ports` module (`Ports`, `ports.Ports`)."""
        node = annotation
        while isinstance(node, ast.Attribute):
            node = node.value
        return isinstance(node, ast.Name) and node.id in ports

    @staticmethod
    def _root(node) -> str | None:
        """The name a receiver chain starts at (`p` for `p.runs`); None at a call or value."""
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
        return node.id if isinstance(node, ast.Name) else None

    @staticmethod
    def _defines_open(tree) -> bool:
        """The module binds the name `open` itself (def, class, assignment, import, parameter)."""
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == "open":
                return True
            if isinstance(n, ast.Name) and n.id == "open" and isinstance(n.ctx, (ast.Store, ast.Del)):
                return True
            if isinstance(n, ast.arg) and n.arg == "open":
                return True
            if isinstance(n, (ast.Import, ast.ImportFrom)) and any(
                    (a.asname or a.name).split(".")[0] == "open" for a in n.names):
                return True
        return False
