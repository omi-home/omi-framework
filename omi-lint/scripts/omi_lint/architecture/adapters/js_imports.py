"""JsImports: imports of one JavaScript text via regex."""
import posixpath
import re

from ..domain.dependency import IoCall

# shortcut: regex also matches imports inside comments and strings; switch to a tokenizer if that causes false layers violations.
_FROM = re.compile(r"""^\s*(?:import|export)\b[^;'"]*?\bfrom\s*["']([^"']+)["']""", re.MULTILINE)
_DYNAMIC = re.compile(r"""\bimport\s*\(\s*["']([^"']+)["']\s*\)""")
_BARE = re.compile(r"""^\s*import\s*["']([^"']+)["']""", re.MULTILINE)


class JsImports:
    def specifiers(self, text: str) -> list[tuple[int, str]]:
        """(line, specifier as written) per import."""
        found: list[tuple[int, str]] = []
        for match in _FROM.finditer(text):
            # Line of the `from "…"` specifier (F2: a multi-line import starts earlier).
            found.append((text.count("\n", 0, match.start(1)) + 1, match.group(1)))
        for pattern in (_DYNAMIC, _BARE):
            for match in pattern.finditer(text):
                found.append((text.count("\n", 0, match.start()) + 1, match.group(1)))
        return found

    def imports(self, text: str, module: str) -> list[tuple[int, str]]:
        """(line, resolved path without extension or bare specifier) per import."""
        return sorted((line, self.resolve(spec, module)) for line, spec in self.specifiers(text))

    def io_calls(self, text: str) -> list[IoCall]:
        """No path I/O check for JavaScript."""
        return []

    def protocol_methods(self, text: str) -> list[tuple[int, str, str]]:
        """No Protocol check for JavaScript (Python only)."""
        return []

    def definitions(self, text: str) -> list[tuple[int, str]]:
        """No definition check for JavaScript (Python only)."""
        return []

    def attribute_names(self, text: str) -> set[str]:
        """No attribute-name check for JavaScript (Python only)."""
        return set()

    @staticmethod
    def resolve(spec: str, module: str) -> str:
        """Relative specifiers resolve against the importing file's folder; bare ones stay."""
        if not spec.startswith("."):
            return spec
        folder = posixpath.dirname(module)
        resolved = posixpath.normpath(posixpath.join(folder, spec))
        return posixpath.splitext(resolved)[0]
