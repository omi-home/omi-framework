"""PythonImports: imports of one Python text via ast."""
import ast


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
                    found.append((node.lineno, base))
                for alias in node.names:
                    if alias.name != "*":
                        found.append((node.lineno, f"{base}.{alias.name}" if base else alias.name))
        return found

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
