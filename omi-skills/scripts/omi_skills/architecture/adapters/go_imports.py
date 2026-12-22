"""Go imports read from text: only the import declarations before the first other declaration."""
import re

_GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$")
_MODULE = re.compile(r'^\s*module\s+("?)([^\s"]+)\1\s*(?://.*)?$', re.M)
_SPEC = re.compile(r'^(?:[\w.]+\s+)?(?:`([^`]*)`|"([^"]*)")')
_DECL = re.compile(r"^(func|type|var|const)\b")


def _strip(text: str) -> list[tuple[int, str]]:
    """(line, code) with comments removed; a string is kept whole."""
    out: list[tuple[int, str]] = []
    in_block = False
    for n, raw in enumerate(text.splitlines(), 1):
        buf, i = [], 0
        while i < len(raw):
            if in_block:
                j = raw.find("*/", i)
                if j < 0:
                    i = len(raw)
                else:
                    in_block, i = False, j + 2
                continue
            two = raw[i:i + 2]
            if two == "//":
                break
            if two == "/*":
                in_block, i = True, i + 2
                continue
            c = raw[i]
            if c in "\"`":
                j = raw.find(c, i + 1)
                j = len(raw) - 1 if j < 0 else j
                buf.append(raw[i:j + 1])
                i = j + 1
                continue
            buf.append(c)
            i += 1
        out.append((n, "".join(buf).strip()))
    return out


class GoImports:
    def imports(self, text: str) -> list[tuple[int, str]]:
        found: list[tuple[int, str]] = []
        grouped = False
        for n, code in _strip(text):
            if not code:
                continue
            if grouped:
                if code.startswith(")"):
                    grouped = False
                    continue
                m = _SPEC.match(code)
                if m:
                    found.append((n, m.group(1) or m.group(2)))
                continue
            if code.startswith("import"):
                rest = code[len("import"):].strip()
                if rest.startswith("("):
                    grouped = True
                    rest = rest[1:].strip()
                    for part in rest.split(";"):
                        part = part.strip()
                        closed = part.endswith(")") and part.count('"') % 2 == 0 and "`" not in part
                        if closed:
                            part = part[:-1].strip()
                        m = _SPEC.match(part)
                        if m:
                            found.append((n, m.group(1) or m.group(2)))
                        if closed:
                            grouped = False
                else:
                    m = _SPEC.match(rest)
                    if m:
                        found.append((n, m.group(1) or m.group(2)))
                continue
            if code.startswith("package"):
                continue
            if _DECL.match(code):
                break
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
