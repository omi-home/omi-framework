"""Go imports read from text: only the import declarations before the first other declaration."""
import re

_GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$")
_MODULE = re.compile(r'^\s*module\s+("?)([^\s"]+)\1\s*(?://.*)?$', re.M)


_TOKEN = re.compile(
    r'(?P<skip>//[^\n]*|/\*.*?(?:\*/|\Z)|\s+)'
    r'|(?P<raw>`[^`]*`?)|(?P<str>"(?:\\.|[^"\\\n])*"?)'
    r'|(?P<word>\w+)|(?P<ch>.)',
    re.S,
)


def _tokens(text: str):
    """(kind, value, line): comments and blanks dropped; kind is str, word or ch."""
    line = 1
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        value = m.group()
        start, line = line, line + value.count("\n")
        if kind == "skip":
            continue
        if kind == "raw":
            kind, value = "str", value[1:-1] if value.endswith("`") and len(value) > 1 else value[1:]
        elif kind == "str":
            kind, value = "str", value[1:-1] if value.endswith('"') and len(value) > 1 else value[1:]
        yield kind, value, start


class _Lazy:
    """Tokens drawn from an iterator only when indexed; has(i) says whether token i exists."""

    def __init__(self, it):
        self._it, self._buf = it, []

    def has(self, i: int) -> bool:
        while len(self._buf) <= i:
            tok = next(self._it, None)
            if tok is None:
                return False
            self._buf.append(tok)
        return True

    def __getitem__(self, i: int):
        return self._buf[i]


class GoImports:
    def imports(self, text: str) -> list[tuple[int, str]]:
        """The import specs after the package clause; the first other token ends the scan."""
        toks = _Lazy(_tokens(text))
        found: list[tuple[int, str]] = []
        i = 0
        if toks.has(0) and toks[0][:2] == ("word", "package"):
            i = 2
        while toks.has(i) and toks[i][:2] in (("word", "import"), ("ch", ";")):
            if toks[i][1] == ";":
                i += 1
                continue
            i += 1
            grouped = toks.has(i) and toks[i][:2] == ("ch", "(")
            i += grouped
            while toks.has(i):
                if grouped and toks[i][:2] == ("ch", ")"):
                    i += 1
                    break
                if grouped and toks[i][:2] == ("ch", ";"):
                    i += 1
                    continue
                if toks[i][0] == "word" or toks[i][1] == ".":
                    i += 1  # alias
                if toks.has(i) and toks[i][0] == "str":
                    found.append((toks[i][2], toks[i][1]))
                    i += 1
                    if not grouped:
                        break
                    continue
                return found  # not a spec: an unclosed group or other code
        return found

    def module(self, go_mod: str) -> str | None:
        m = _MODULE.search(go_mod)
        return m.group(2) if m else None

    def generated(self, text: str) -> bool:
        for line in text.splitlines():
            if line.startswith("package ") or line == "package":
                return False
            if _GENERATED.match(line.rstrip()):
                return True
        return False
