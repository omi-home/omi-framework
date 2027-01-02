"""WebImports: imports and fetch calls of one TypeScript or JavaScript text."""
import re

from .js_imports import JsImports
from .ts_paths import read_aliases

_FETCH = re.compile(r"(?<![\w.])fetch\s*\(")
_COMMENT_LINE = ("//", "/*", "*")
_OPERATORS = "?:=|&!+-*/%<"
_WORDS_BEFORE_CALL = ("await", "case", "return", "typeof", "void")
_WORD = re.compile(r"([A-Za-z_$][\w$]*)\s*$")


def _string_end(text: str, i: int) -> int:
    """Index just past the string whose quote is at i; a `'` or `"` one ends at its line break."""
    q = text[i]
    i += 1
    n = len(text)
    while i < n:
        c = text[i]
        if c == q:
            return i + 1
        if c == "\n" and q != "`":
            return i
        i += 2 if c == "\\" else 1
    return i


def _mask_comments(text: str) -> str:
    """Comments blanked to spaces, line breaks kept, strings left whole."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            i = _string_end(text, i)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j == -1 else j
            out[i:j] = " " * (j - i)
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            out[i:j] = [c if c == "\n" else " " for c in text[i:j]]
            i = j
        else:
            i += 1
    return "".join(out)


def _closing(text: str, i: int) -> int | None:
    """Index of the bracket closing the one at i, or None; strings are skipped."""
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            i = _string_end(text, i)
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


class WebImports:
    def imports(self, text: str, rel: str, aliases: dict[str, str]) -> list[tuple[int, str]]:
        """(line, app-relative path without extension, or the bare specifier) per import."""
        js = JsImports()
        out = []
        for line, spec in js.specifiers(text):
            if spec.startswith("."):
                out.append((line, js.resolve(spec, rel)))
                continue
            best = max((a for a in aliases if spec.startswith(a)), key=len, default=None)
            out.append((line, aliases[best] + spec[len(best):] if best is not None else spec))
        return sorted(out)

    def fetch_calls(self, text: str) -> list[int]:
        """Lines with a call of the global `fetch(`, comments and fetch signatures left out."""
        clean = _mask_comments(text)
        out = []
        at = 0
        for line, raw in enumerate(text.splitlines(keepends=True), 1):
            # the calls are found in the original text, as before; the masked one answers,
            # per `fetch(`, whether it is a signature or a definition, and a line reports once.
            if not raw.lstrip().startswith(_COMMENT_LINE):
                for found in _FETCH.finditer(raw):
                    if self._is_call(clean, at + found.start(), at + found.end()):
                        out.append(line)
                        break
            at += len(raw)
        return out

    @staticmethod
    def _is_call(clean: str, start: int, end: int) -> bool:
        if clean[end - 1] != "(":
            return True   # the bracket itself was blanked: the reading is wrong, report the line
        close = _closing(clean, end - 1)
        if close is None:
            return True
        i = close + 1
        while i < len(clean) and clean[i].isspace():
            i += 1
        after = clean[i] if i < len(clean) else ""
        if after == "{":
            return False
        if after != ":":
            return True
        i = start - 1
        while i >= 0 and clean[i].isspace():
            i -= 1
        last = clean[i] if i >= 0 else ""
        if last == ">" and i >= 1 and clean[i - 1] == "=":
            last = "=>"
        if last == "=>" or last in _OPERATORS:
            return True
        line_start = clean.rfind("\n", 0, start) + 1
        word = _WORD.search(clean[line_start:start])
        return word is not None and word.group(1) in _WORDS_BEFORE_CALL

    def aliases(self, tsconfig: str | None, has_src: bool) -> dict[str, str]:
        return read_aliases(tsconfig, has_src)
