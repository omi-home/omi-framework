"""WebImports: imports and fetch calls of one TypeScript or JavaScript text."""
import re

from .js_imports import JsImports
from .ts_paths import read_aliases

_FETCH = re.compile(r"(?<![\w.])fetch\s*\(")
_COMMENT_LINE = ("//", "/*", "*")


class WebImports:
    def imports(self, text: str, rel: str, aliases: dict[str, str]) -> list[tuple[int, str]]:
        """(line, app-relative path without extension, or the bare specifier) per import."""
        out = []
        # A specifier JsImports resolves differently for another file folder is relative: no alias applies to it.
        resolved = JsImports().imports(text, rel)
        probe = JsImports().imports(text, "\0/\0")
        for (line, spec), (_, other) in zip(resolved, probe):
            best = None if spec != other else max((a for a in aliases if spec.startswith(a)), key=len, default=None)
            out.append((line, aliases[best] + spec[len(best):] if best is not None else spec))
        return out

    def fetch_calls(self, text: str) -> list[int]:
        """Lines with a call of the global `fetch(`, comment lines left out."""
        return [n for n, line in enumerate(text.splitlines(), 1)
                if not line.lstrip().startswith(_COMMENT_LINE) and _FETCH.search(line)]

    def aliases(self, tsconfig: str | None, has_src: bool) -> dict[str, str]:
        return read_aliases(tsconfig, has_src)
