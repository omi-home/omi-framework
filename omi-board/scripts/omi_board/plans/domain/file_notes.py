"""Delete/move intent read from a task's Modify notes: the parser keeps only the path, so the note is
recovered from the body it stores. A delete word counts only when aimed at the file itself; a move
takes only the backticked names right after the move word (a bare word like `and` between them is fine)."""
import re

_BACKTICK = re.compile(r"`([^`]+)`")
_DELETE_FILE = re.compile(
    r"\b(?:delete\s+it\b(?!\s+from\s+`)|deletes\s+it\b(?!\s+from\s+`)|delete\s+the\s+(?:file|module)\b"
    r"|deletes\s+(?:the\s+)?(?:file|module)\b|the\s+file\s+is\s+gone\b)", re.I)
_WHOLE_NOTE = re.compile(r"\(\s*(?:deleted|delete\s+it|remove\s+it)\s*\)\s*\.?\s*$", re.I)
_MOVE = re.compile(r"\b(?:move|moves|moved|moving)\b", re.I)
_STOP = ("to", "out", "into")


def _modify_lines(task: dict):
    for raw in (task.get("body") or "").splitlines():
        stripped = raw.strip()
        if stripped.startswith("-") and "Modify:" in stripped:
            yield stripped


def deleted_modules(task: dict) -> list[str]:
    """Modify paths the task deletes: the bullet's note says the file itself goes."""
    out = []
    listed = {path for _, path in task.get("files", [])}
    for stripped in _modify_lines(task):
        if not (_DELETE_FILE.search(stripped) or _WHOLE_NOTE.search(stripped)):
            continue
        for span in _BACKTICK.findall(stripped):
            path = span.strip()
            if path.endswith(".py") and path in listed and path not in out:
                out.append(path)
    return out


def moved_names(task: dict, module: str) -> list[str]:
    """Names the task moves out of `module`: the backticked identifiers right after the move word,
    up to `to`/`out`/`into` (names named later on the line, e.g. "`helper` stays", do not count)."""
    out = []
    for stripped in _modify_lines(task):
        if f"`{module}`" not in stripped or not _MOVE.search(stripped) \
                or re.search(r"\bnot\s+\w*\s*mov", stripped, re.I):
            continue
        tail = _MOVE.search(stripped).end()
        for m in re.finditer(r"`([^`]+)`", stripped[tail:]):
            word = m.group(1).strip().split("(")[0].strip()
            if word.lower() in _STOP:
                break
            if re.fullmatch(r"[A-Za-z_]\w*", word or "") and word not in out:
                out.append(word)
            else:
                break
    return out
