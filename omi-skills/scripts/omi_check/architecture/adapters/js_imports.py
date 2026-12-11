"""JsImports: imports of one JavaScript text via regex."""
import posixpath
import re

_FROM = re.compile(r"""(?:import|export)\b[^;'"]*?\bfrom\s*["']([^"']+)["']""")
_DYNAMIC = re.compile(r"""\bimport\s*\(\s*["']([^"']+)["']\s*\)""")
_BARE = re.compile(r"""^\s*import\s*["']([^"']+)["']""", re.MULTILINE)


class JsImports:
    def imports(self, text: str, module: str) -> list[tuple[int, str]]:
        """(line, resolved path without extension or bare specifier) per import."""
        found: list[tuple[int, str]] = []
        for pattern in (_FROM, _DYNAMIC, _BARE):
            for match in pattern.finditer(text):
                found.append((text.count("\n", 0, match.start()) + 1, self._resolve(match.group(1), module)))
        return sorted(found)

    @staticmethod
    def _resolve(spec: str, module: str) -> str:
        """Relative specifiers resolve against the importing file's folder; bare ones stay."""
        if not spec.startswith("."):
            return spec
        folder = posixpath.dirname(module)
        resolved = posixpath.normpath(posixpath.join(folder, spec))
        return posixpath.splitext(resolved)[0]
