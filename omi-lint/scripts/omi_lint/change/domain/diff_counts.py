"""Counts over a diff: test definitions, assertions and comment lines (pure)."""
import fnmatch
import re
from pathlib import PurePosixPath


_TEST_PATTERNS = (
    re.compile(r"^\s*(async\s+)?def\s+test\w*\s*\("),
    re.compile(r"^\s*(test|it)(\.\w+)?\s*\("),
    re.compile(r"^func\s+Test\w*\s*\("),
    re.compile(r"^\s*\[(Fact|Theory|Test|TestMethod|TestCase)\b"),
)
_ASSERT_PATTERNS = (
    re.compile(r"^\s*assert\b"),
    re.compile(r"\bself\.assert\w*\s*\("),
    re.compile(r"\bpytest\.raises\s*\("),
    re.compile(r"\bexpect\s*\("),
    re.compile(r"\bassert(\.\w+)?\s*\("),
    re.compile(r"\bt\.(Error|Errorf|Fatal|Fatalf)\s*\("),
    re.compile(r"\b(require|assert)\.\w+\s*\("),
    re.compile(r"\bAssert\.\w+\s*\("),
)
_TEST_FILE_GLOBS = ("test_*.py", "*_test.py", "*_test.go", "*.test.mjs", "*.test.js",
                    "*.test.ts", "*.test.tsx", "*Tests.cs")


def matches_test_glob(path: str) -> bool:
    name = PurePosixPath(path).name
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in _TEST_FILE_GLOBS)


def is_test_file(path: str | None) -> bool:
    if not path:
        return False
    parts = PurePosixPath(path).parts
    if "tests" in parts or "test" in parts:
        return True
    return matches_test_glob(path)


def _diff_lines(diff_text: str):
    """(removed, path, body) for every `+`/`-` content line of a unified diff; path is the old path for a removed
    line, the new path for an added one, None for /dev/null."""
    old_path: str | None = None
    new_path: str | None = None

    def header(path: str) -> str | None:
        return None if path == "/dev/null" else path

    in_hunk = False
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
            continue
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk:
            if line.startswith("--- "):
                rest = line[4:].strip()
                old_path = header(rest[2:] if rest.startswith("a/") else rest)
                new_path = None
                continue
            if line.startswith("+++ "):
                rest = line[4:].strip()
                new_path = header(rest[2:] if rest.startswith("b/") else rest)
                continue
        if line.startswith("+") or line.startswith("-"):
            removed = line.startswith("-")
            yield removed, old_path if removed else new_path, line[1:]


def count_tests(diff_text: str) -> list[dict]:
    """Per-file test-definition and assertion counts from a unified diff; only files with a change, sorted by path."""
    removed: dict[str, int] = {}
    added: dict[str, int] = {}
    asserts_removed: dict[str, int] = {}
    asserts_added: dict[str, int] = {}
    for is_removed, path, body in _diff_lines(diff_text):
        is_assert_line = any(p.search(body) for p in _ASSERT_PATTERNS)
        is_test_def = any(p.search(body) for p in _TEST_PATTERNS)
        if (not is_test_def and not is_assert_line) or not is_test_file(path):
            continue
        defs, asserts = (removed, asserts_removed) if is_removed else (added, asserts_added)
        if is_test_def:
            defs[path] = defs.get(path, 0) + 1
        if is_assert_line:
            asserts[path] = asserts.get(path, 0) + 1
    paths = sorted(set(removed) | set(added) | set(asserts_removed) | set(asserts_added))
    return [{"path": p, "removed": removed.get(p, 0), "added": added.get(p, 0),
             "asserts_removed": asserts_removed.get(p, 0),
             "asserts_added": asserts_added.get(p, 0)} for p in paths]


_LOCKFILE_NAMES = {"go.sum", "package-lock.json", "pnpm-lock.yaml", "uv.lock", "yarn.lock", "Cargo.lock",
                   "poetry.lock"}
_MARKDOWN = (".md", ".markdown")
_SHORTCUT = re.compile(r"^(#|//).*\bshortcut:")


def _is_comment(body: str) -> bool:
    text = body.strip()
    if text.startswith(("//", '"""', "'''")):
        return True
    return text.startswith("#") and (len(text) == 1 or text[1].isspace())


def count_comments(diff_text: str) -> dict:
    """Comment, docstring and `shortcut:` marker lines removed and added by a unified diff, in total and per path
    (`files`); a comment line starts with `#` and a space (not `#!`, `#[`, `#include`), `//` or a docstring quote.
    Lockfiles and Markdown files are skipped."""
    keys = ("comments_removed", "comments_added", "shortcuts_removed", "shortcuts_added")
    files: dict[str, dict] = {}
    for removed, path, body in _diff_lines(diff_text):
        if not path or PurePosixPath(path).name in _LOCKFILE_NAMES or path.endswith(_MARKDOWN) \
                or not _is_comment(body):
            continue
        row = files.setdefault(path, dict.fromkeys(keys, 0))
        side = "removed" if removed else "added"
        row[f"comments_{side}"] += 1
        if _SHORTCUT.match(body.strip()):
            row[f"shortcuts_{side}"] += 1
    return {**{k: sum(r[k] for r in files.values()) for k in keys}, "files": dict(sorted(files.items()))}
