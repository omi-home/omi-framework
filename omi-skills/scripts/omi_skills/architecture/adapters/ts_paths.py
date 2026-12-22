"""Path aliases of a tsconfig.json text (JSON with comments and trailing commas)."""
import json
import posixpath
import re

_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def _strip_comments(text: str) -> str:
    """Drop // and /* */ comments, leaving strings (which may hold `//`) alone."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def read_aliases(text: str | None, has_src: bool) -> dict[str, str]:
    """Alias prefix -> app-relative folder prefix, e.g. {"@/": "src/"}; the default without a usable `paths`."""
    default = {"@/": "src/" if has_src else ""}
    if not text:
        return default
    try:
        options = json.loads(_TRAILING_COMMA.sub(r"\1", _strip_comments(text))).get("compilerOptions") or {}
        paths = options.get("paths") or {}
        base = options.get("baseUrl") or "."
        found: dict[str, str] = {}
        for pattern, targets in paths.items():
            if pattern == "*" or not (pattern.endswith("*") and targets and targets[0].endswith("*")):
                continue  # `*` matches every import; shortcut: only `prefix*` patterns; an exact alias or a bare baseUrl import is not resolved
            folder = posixpath.normpath(posixpath.join(base, targets[0][:-1] or "."))
            found[pattern[:-1]] = "" if folder == "." else folder.removeprefix("./") + "/"
    except (ValueError, AttributeError, TypeError):
        return default
    return found or default
