"""PythonImports: imports of one Python text via ast."""
import ast


class PythonImports:
    def imports(self, text: str, module: str) -> list[tuple[int, str]]:
        """(line, absolute dotted module) per import; [] on a syntax error."""
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return []
        found: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.append((node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom):
                base = self._base(node, module)
                # Absolute from-imports name the base module; relative ones also name
                # each member (`from ..domain import findings` -> domain + domain.findings,
                # `from . import ports` -> use_cases.ports only).
                if node.level == 0 or node.module:
                    found.append((node.lineno, base))
                if node.level > 0:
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
