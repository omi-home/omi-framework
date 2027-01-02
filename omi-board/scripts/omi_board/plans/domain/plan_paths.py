"""The path rules of a Modify line: a folder or a dotted symbol is not a file path; a test path
names a test file. (Existence is the use case's check, against the repo and earlier tasks' Creates.)"""
import re

_DOTTED = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
_TEST_NAME = re.compile(r"(?:\.(?:test|spec)\.[cm]?[jt]sx?|_test\.go|Tests\.cs)$")


def path_error(path: str) -> str | None:
    """Why a Modify path is not a file path, or None. Existence is judged by the use case first (an
    existing `go.mod` is a file whatever its extension); this is only the fallback for a missing path:
    a bare dotted name (`pkg.mod`, `omi_board.items`) reads as a symbol."""
    if path.endswith("/"):
        return "is a folder, not a file"
    if "/" not in path and _DOTTED.search(path):
        return "is a dotted symbol, not a file path"
    return None


def is_test(path: str) -> bool:
    parts = path.split("/")
    return ("tests" in parts[:-1] or parts[-1].startswith("test_")
            or parts[-1].endswith("_test.py") or bool(_TEST_NAME.search(parts[-1])))


def own_folder(path: str, repo: str) -> str | None:
    """`path` without the repo's own folder at its start: the whole `repo` path (a nested repo, from the
    workspace) first, else its last part; None when neither is the first part of `path`."""
    if repo and path.startswith(repo.rstrip("/") + "/"):
        rest = path[len(repo.rstrip("/")) + 1:]
        if rest:
            return rest
    first, sep, rest = path.partition("/")
    name = repo.rstrip("/").split("/")[-1]
    return rest if sep and rest and name and first == name else None
