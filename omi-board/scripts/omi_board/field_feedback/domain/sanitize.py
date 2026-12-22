"""The sanitizer: redact project detail from a report, or refuse a report with too much of it.

Order: URLs, emails, tokens, paths, `redact` words; each match is one `[redacted]`, never matched again.
"""
import re

from omi_board.shared.domain.errors import BoardError

REFUSAL = "field-feedback: too much project detail; rewrite in framework terms"
MAX_BLOCK_LINES = 5
MAX_REDACTIONS = 5
REDACTED = "[redacted]"

_DONE = re.compile(re.escape(REDACTED))
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_URL = re.compile(r"\b[a-z][a-z0-9+.-]+://[^\s<>\"'`)\]]+"            # any scheme of 2+ chars; C:/ stays a path
                  r"|(?<![\w.+-])[\w.+-]+@[a-z0-9.-]+:[^\s<>\"'`)\]]+", re.I)  # a git remote in scp form
_OURS = re.compile(r"https://github\.com/omi-home/omi-framework(?:[/?#].*)?", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_TOKEN = re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}|\bghp_[A-Za-z0-9]{16,}|\bBearer\s+[A-Za-z0-9._~+/=\-]{16,}"
                    r"|(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9_\-])")
_PATH = re.compile(r"(?<![\w])[A-Za-z]:[\\/]"                 # X:/ or X:\
                   r"|(?<![\w./~])~/"                         # ~/
                   r"|(?<![\w\\])\\\\[^\s\\]+\\"              # \\host\
                   r"|(?<![\w.~])(?<!:/)/[^\s/\"'`]+/[^\s/\"'`]")  # /a/b (two or more segments)
_QUOTES = {'"': '"', "'": "'", "`": "`"}
_TRAILING = ".,;:!?)]}>"


def _check_blocks(text: str) -> None:
    """Refuse a fenced block longer than MAX_BLOCK_LINES between its fences; an unclosed one runs to the end."""
    fence, inside = None, 0
    for line in text.splitlines():
        m = _FENCE.match(line)
        if fence is None:
            if m:
                fence, inside = m.group(1), 0
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip()[len(m.group(1)):].strip():
            fence = None
        else:
            inside += 1
            if inside > MAX_BLOCK_LINES:
                raise BoardError(REFUSAL)


def _fresh(text: str, replace) -> tuple[str, int]:
    """Apply `replace(part) -> (part, count)` to the text outside earlier `[redacted]` marks."""
    parts, total, last = [], 0, 0
    for m in list(_DONE.finditer(text)) + [None]:
        end = m.start() if m else len(text)
        part, count = replace(text[last:end])
        parts.append(part + (m.group(0) if m else ""))
        total += count
        last = m.end() if m else last
    return "".join(parts), total


def _sub(pattern, keep=lambda s: False):
    def replace(part):
        count = 0

        def one(m):
            nonlocal count
            if keep(m.group(0)):
                return m.group(0)
            count += 1
            return REDACTED
        return pattern.sub(one, part), count
    return replace


def _urls(part):
    count = 0

    def one(m):
        nonlocal count
        url = m.group(0).rstrip(_TRAILING)
        if _OURS.fullmatch(url):
            return m.group(0)
        count += 1
        return REDACTED + m.group(0)[len(url):]
    return _URL.sub(one, part), count


def _allowed(path: str, roots: list[str]) -> bool:
    norm = path.replace("\\", "/").rstrip("/").lower()
    for root in roots:
        r = root.replace("\\", "/").rstrip("/").lower()
        if r and (norm == r or norm.startswith(r + "/")):
            return True
    return False


def _paths(roots):
    def replace(part):
        out, count, pos = [], 0, 0
        while (m := _PATH.search(part, pos)) is not None:
            start = m.start()
            close = _QUOTES.get(part[start - 1]) if start > 0 else None
            end = part.find(close, start) if close else -1
            if end < 0 or "\n" in part[start:end]:
                end = start
                while end < len(part) and not part[end].isspace() and part[end] not in "\"'`":
                    end += 1
                while end > start and part[end - 1] in _TRAILING and not part[start:end].endswith("<KEY>"):
                    end -= 1
            path = part[start:end]
            out.append(part[pos:start])
            if _allowed(path, roots):
                out.append(path)
            else:
                out.append(REDACTED)
                count += 1
            pos = end
        out.append(part[pos:])
        return "".join(out), count
    return replace


def sanitize(text: str, redact: list[str], allowed_roots: list[str]) -> tuple[str, int]:
    _check_blocks(text)
    total = 0
    steps = [_urls, _sub(_EMAIL), _sub(_TOKEN, keep=_plain_run), _paths(allowed_roots)]
    words = [w for w in redact if w.strip()]
    if words:
        steps.append(_sub(re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(w.strip()) for w in words)
                                     + r")(?![A-Za-z0-9_])", re.I)))
    for step in steps:
        text, count = _fresh(text, step)
        total += count
    if total > MAX_REDACTIONS:
        raise BoardError(REFUSAL)
    return text, total


def _plain_run(s: str) -> bool:
    """A long run without upper case, lower case and digits all present is a name, not a token."""
    if s.startswith(("sk-", "ghp_", "Bearer")):
        return False
    return not (any(c.isupper() for c in s) and any(c.islower() for c in s) and any(c.isdigit() for c in s))
