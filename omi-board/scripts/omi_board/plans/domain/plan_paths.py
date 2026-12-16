"""The path rules of a Modify line: a folder or a dotted symbol is not a file path; a test path
names a test file. (Existence is the use case's check, against the repo and earlier tasks' Creates.)"""
import re

_DOTTED = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")


def path_error(path: str) -> str | None:
    """Why a Modify path is not a file path, or None (existence is not judged here). A bare name with a
    known-compiler extension (`extra.go`) is a file path; `pkg.mod`/`omi_board.items` are symbols."""
    if path.endswith("/"):
        return "is a folder, not a file"
    if "/" not in path and _DOTTED.search(path) and not re.fullmatch(r"[\w-]+\.(?:go|py|js|mjs|ts|tsx|json|md|html|css|sh)", path):
        return "is a dotted symbol, not a file path"
    return None


def is_test(path: str) -> bool:
    parts = path.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1].endswith("_test.py")
